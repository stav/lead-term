#!/usr/bin/env python
"""
Simple CRM CLI for managing leads and call logs.

Usage:
    python crm.py list [--all] [-s] [--checked] [-w] - List leads (--all includes final, -s groups by status, --checked shows eligibility check dates, -w/--working shows leads we're working on)
    python crm.py next                    - Get next lead to call
    python crm.py skip <id>               - Skip lead for 1 week (or --days N)
    python crm.py view <id>               - View lead details and call history
    python crm.py call <id>               - Log a call for a lead
    python crm.py text <id>               - Log a text message sent to a lead
    python crm.py status <id>             - Change lead status (no call logged)
    python crm.py search <name or phone>  - Search for a lead
    python crm.py update <id> [options]   - Update a lead's info
    python crm.py stats                   - Show call/text statistics
    python crm.py dispositions            - List available dispositions
    python crm.py followups               - Show leads needing follow-up
    python crm.py dash                    - Show active leads with at least 1 call
    python crm.py n2m                     - Show New to Medicare leads (2x commission!)

Update options:
    --phone <number>    Update phone number
    --notes <text>      Update/set notes for the lead
    --followup <date>   Update follow-up date (YYYY-MM-DD) on most recent call
"""

import sqlite3
import sys
import subprocess
import threading
from datetime import datetime, date

DB_PATH = 'leads_crm.db'

# In-memory cache for plan names (populated from database)
PLAN_CACHE = {}

def get_plan_info(contract_pbp_segment):
    """Get full plan info from contract code. Returns dict with plan details or None."""
    if not contract_pbp_segment:
        return None

    # Extract contract-pbp (first two parts, e.g., H1285-001 from H1285-001-000)
    parts = contract_pbp_segment.split('-')
    if len(parts) >= 2:
        contract_pbp = f"{parts[0]}-{parts[1]}"
    else:
        contract_pbp = contract_pbp_segment

    # Check in-memory cache first
    if contract_pbp in PLAN_CACHE:
        return PLAN_CACHE[contract_pbp]

    # Check database
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute('''
            SELECT plan_name, carrier, plan_type, food_card_amount, otc_allowance, star_rating
            FROM plans WHERE contract_pbp = ?
        ''', (contract_pbp,))
        row = cursor.fetchone()
        if row and row['plan_name']:
            plan_info = {
                'plan_name': row['plan_name'],
                'carrier': row['carrier'],
                'plan_type': row['plan_type'],
                'food_card': row['food_card_amount'],
                'otc': row['otc_allowance'],
                'stars': row['star_rating'],
            }
            PLAN_CACHE[contract_pbp] = plan_info
            conn.close()
            return plan_info
    except sqlite3.OperationalError:
        pass  # Table doesn't exist yet
    conn.close()

    return None

def get_plan_name(contract_pbp_segment, async_fetch=True):
    """Get plan name from contract code. Returns (name, is_fetching) tuple."""
    plan_info = get_plan_info(contract_pbp_segment)
    if plan_info:
        return plan_info['plan_name'], False

    # Unknown plan - kick off async fetch if requested
    if async_fetch:
        parts = contract_pbp_segment.split('-')
        if len(parts) >= 2:
            contract_pbp = f"{parts[0]}-{parts[1]}"
        else:
            contract_pbp = contract_pbp_segment
        threading.Thread(target=fetch_plan_name_async, args=(contract_pbp,), daemon=True).start()
        return None, True

    return None, False

def fetch_plan_name_async(contract_pbp):
    """Fetch plan name from web in background and cache it."""
    try:
        # Use curl to search medicareadvantage.com
        url = f"https://www.medicareadvantage.com/search?q={contract_pbp}"
        result = subprocess.run(
            ['curl', '-s', '-L', '--max-time', '10', url],
            capture_output=True, text=True, timeout=15
        )

        if result.returncode == 0:
            html = result.stdout
            # Try to extract plan name from the HTML
            import re
            # Look for plan name patterns in the HTML
            match = re.search(r'<h[12][^>]*>([^<]*' + re.escape(contract_pbp.split('-')[0]) + r'[^<]*)</h[12]>', html, re.IGNORECASE)
            if match:
                plan_name = match.group(1).strip()
                if plan_name and len(plan_name) < 100:
                    save_plan_to_cache(contract_pbp, plan_name)
                    return

            # Alternative: look for title tag
            match = re.search(r'<title>([^<]*' + re.escape(contract_pbp.split('-')[0]) + r'[^<]*)</title>', html, re.IGNORECASE)
            if match:
                plan_name = match.group(1).split('|')[0].strip()
                if plan_name and len(plan_name) < 100:
                    save_plan_to_cache(contract_pbp, plan_name)
    except Exception:
        pass  # Silently fail for background fetch

def save_plan_to_cache(contract_pbp, plan_name):
    """Save plan name to database."""
    conn = get_conn()
    cursor = conn.cursor()
    try:
        cursor.execute('''
            CREATE TABLE IF NOT EXISTS plans (
                contract_pbp TEXT PRIMARY KEY,
                plan_name TEXT,
                carrier TEXT,
                plan_type TEXT,
                food_card_amount TEXT,
                otc_allowance TEXT,
                star_rating TEXT,
                fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        ''')
        cursor.execute('''
            INSERT OR REPLACE INTO plans (contract_pbp, plan_name, fetched_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
        ''', (contract_pbp, plan_name))
        conn.commit()
        PLAN_CACHE[contract_pbp] = {'plan_name': plan_name}  # Update in-memory cache
    except Exception:
        pass
    finally:
        conn.close()

def format_phone(phone):
    """Format phone number as XXX-XXX-XXXX"""
    p = str(phone)
    if len(p) == 10:
        return f'{p[:3]}-{p[3:6]}-{p[6:]}'
    return p

def format_dob(dob):
    """Format DOB without time and calculate age."""
    if not dob:
        return ''
    # Remove time portion (e.g., "May 28 1953 12:00AM" -> "May 28 1953")
    dob_clean = dob.replace(' 12:00AM', '').replace(' 12:00PM', '')
    # Try to parse and calculate age
    try:
        from datetime import datetime
        birth = datetime.strptime(dob_clean, '%b %d %Y')
        today = datetime.today()
        age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
        return f"{dob_clean} (age {age})"
    except:
        return dob_clean

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def ensure_schema():
    """Ensure database has latest schema updates."""
    conn = get_conn()
    cursor = conn.cursor()
    # Add contact_type column if it doesn't exist
    try:
        cursor.execute("ALTER TABLE call_log ADD COLUMN contact_type TEXT DEFAULT 'call'")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # Column already exists
    # Add skip_until column if it doesn't exist
    try:
        cursor.execute("ALTER TABLE leads ADD COLUMN skip_until DATE")
        conn.commit()
    except sqlite3.OperationalError:
        pass  # Column already exists
    conn.close()

def list_leads(show_all=False, group_by_status=False, show_checked=False):
    conn = get_conn()
    cursor = conn.cursor()

    final_statuses = ('Do Not Call', 'Wrong Number', 'Disconnected', 'Sale Made', 'Not Interested')

    # Choose last column based on --checked flag
    if show_checked:
        last_col = "substr(checked_at, 1, 10) as we_checked, substr(last_eligibility_check_dt, 1, 10) as cms_checked"
        last_col_header = None  # handled separately
    else:
        last_col = "COALESCE(notes, (SELECT notes FROM call_log WHERE lead_id = leads.id AND notes IS NOT NULL ORDER BY call_date DESC LIMIT 1)) as notes"
        last_col_header = "Notes"

    if group_by_status:
        if show_all:
            cursor.execute(f'''
                SELECT id, first_name, last_name, phone, COALESCE(status, 'New') as status,
                       (SELECT COUNT(*) FROM call_log WHERE lead_id = leads.id) as calls,
                       {last_col}
                FROM leads
                ORDER BY status, id
            ''')
        else:
            cursor.execute(f'''
                SELECT id, first_name, last_name, phone, COALESCE(status, 'New') as status,
                       (SELECT COUNT(*) FROM call_log WHERE lead_id = leads.id) as calls,
                       {last_col}
                FROM leads
                WHERE status NOT IN (?, ?, ?, ?, ?)
                ORDER BY status, id
            ''', final_statuses)

        rows = cursor.fetchall()
        current_status = None
        status_count = 0
        for row in rows:
            if row['status'] != current_status:
                if current_status is not None:
                    print(f"  ({status_count} leads)\n")
                current_status = row['status']
                status_count = 0
                print(f"\n=== {current_status} ===")
                if show_checked:
                    print(f"{'ID':<5} {'Name':<20} {'Phone':<14} {'Status':<15} {'Calls':<6} {'We Checked':<12} {'CMS Date':<10}")
                else:
                    print(f"{'ID':<5} {'Name':<20} {'Phone':<14} {'Status':<15} {'Calls':<6} {last_col_header:<30}")
                print("-" * 85)
            status_count += 1
            name = f"{row['first_name']} {row['last_name']}"[:19]
            if show_checked:
                we_checked = row['we_checked'] or '-'
                cms_checked = row['cms_checked'] or '-'
                print(f"{row['id']:<5} {name:<20} {format_phone(row['phone']):<14} {row['status'] or 'New':<15} {row['calls']:<6} {we_checked:<12} {cms_checked:<10}")
            else:
                last_val = row['notes'] or ''
                if last_val == 'Basic text script':
                    last_val = ''
                last_val = str(last_val)[:30]
                print(f"{row['id']:<5} {name:<20} {format_phone(row['phone']):<14} {row['status'] or 'New':<15} {row['calls']:<6} {last_val:<30}")
        if current_status is not None:
            print(f"  ({status_count} leads)")
        print(f"\nTotal: {len(rows)} leads")
    else:
        if show_all:
            cursor.execute(f'''
                SELECT id, first_name, last_name, phone, status,
                       (SELECT COUNT(*) FROM call_log WHERE lead_id = leads.id) as calls,
                       {last_col}
                FROM leads
                ORDER BY id
            ''')
        else:
            cursor.execute(f'''
                SELECT id, first_name, last_name, phone, status,
                       (SELECT COUNT(*) FROM call_log WHERE lead_id = leads.id) as calls,
                       {last_col}
                FROM leads
                WHERE status NOT IN (?, ?, ?, ?, ?)
                ORDER BY id
            ''', final_statuses)

        rows = cursor.fetchall()
        if show_checked:
            print(f"\n{'ID':<5} {'Name':<20} {'Phone':<14} {'Status':<15} {'Calls':<6} {'We Checked':<12} {'CMS Date':<10}")
        else:
            print(f"\n{'ID':<5} {'Name':<20} {'Phone':<14} {'Status':<15} {'Calls':<6} {last_col_header:<22}")
        print("-" * 85)
        for row in rows:
            name = f"{row['first_name']} {row['last_name']}"[:19]
            if show_checked:
                we_checked = row['we_checked'] or '-'
                cms_checked = row['cms_checked'] or '-'
                print(f"{row['id']:<5} {name:<20} {format_phone(row['phone']):<14} {row['status'] or 'New':<15} {row['calls']:<6} {we_checked:<12} {cms_checked:<10}")
            else:
                last_val = row['notes'] or ''
                if last_val == 'Basic text script':
                    last_val = ''
                last_val = str(last_val)[:22]
                print(f"{row['id']:<5} {name:<20} {format_phone(row['phone']):<14} {row['status'] or 'New':<15} {row['calls']:<6} {last_val:<22}")

        print(f"\nTotal: {len(rows)} leads")
    conn.close()

def get_next_lead():
    conn = get_conn()
    cursor = conn.cursor()

    # Priority: New leads first, then those needing follow-up, then by least recent call
    # Exclude skipped leads (skip_until > today)
    cursor.execute('''
        SELECT l.id
        FROM leads l
        WHERE l.status NOT IN ('Do Not Call', 'Wrong Number', 'Disconnected', 'Sale Made', 'Not Interested')
          AND (l.skip_until IS NULL OR l.skip_until <= date('now'))
        ORDER BY
            CASE WHEN l.status = 'New' OR l.status IS NULL THEN 0 ELSE 1 END,
            CASE WHEN l.status = 'Callback Requested' THEN 0 ELSE 1 END,
            (SELECT COUNT(*) FROM call_log WHERE lead_id = l.id) ASC,
            (SELECT MAX(call_date) FROM call_log WHERE lead_id = l.id) ASC NULLS FIRST
        LIMIT 1
    ''')

    row = cursor.fetchone()
    conn.close()

    if row:
        print("\n=== NEXT LEAD TO CALL ===")
        view_lead(row['id'])
        print(f"\nTo log a call: python crm.py call {row['id']}")
        print(f"To skip:       python crm.py skip {row['id']}")
    else:
        print("No leads available to call!")

def skip_lead(lead_id, days=7):
    """Skip a lead for a specified number of days."""
    conn = get_conn()
    cursor = conn.cursor()

    # Verify lead exists
    cursor.execute('SELECT id, first_name, last_name FROM leads WHERE id = ?', (lead_id,))
    lead = cursor.fetchone()
    if not lead:
        print(f"Lead ID {lead_id} not found.")
        conn.close()
        return

    # Set skip_until date
    cursor.execute('''
        UPDATE leads SET skip_until = date('now', '+' || ? || ' days')
        WHERE id = ?
    ''', (days, lead_id))

    conn.commit()
    print(f"\n[OK] Skipped {lead['first_name']} {lead['last_name']} for {days} days")
    conn.close()

    # Show the next lead
    get_next_lead()

def view_lead(lead_id):
    conn = get_conn()
    cursor = conn.cursor()

    cursor.execute('SELECT * FROM leads WHERE id = ?', (lead_id,))
    lead = cursor.fetchone()

    if not lead:
        print(f"Lead ID {lead_id} not found.")
        return

    print(f"\n{'='*50}")
    print(f"LEAD #{lead['id']}: {lead['first_name']} {lead['last_name']}")
    print(f"{'='*50}")
    print(f"Phone: {format_phone(lead['phone'])}")
    print(f"DOB: {format_dob(lead['dob'])}")
    print(f"Address: {lead['street_address1']}")
    if lead['street_address2']:
        print(f"         {lead['street_address2']}")
    print(f"         {lead['city']}, {lead['state']} {lead['zip']}")
    print(f"County: {lead['county']}")
    print(f"Medicaid #: {lead['medicaid_number']}")
    print(f"MBI: {lead['mbi']}")
    print(f"FMO: {lead['fmo']}")
    print(f"Status: {lead['status'] or 'New'}")
    # Show next follow-up date if set
    cursor.execute('''
        SELECT follow_up_date FROM call_log
        WHERE lead_id = ? AND follow_up_date IS NOT NULL
        ORDER BY call_date DESC LIMIT 1
    ''', (lead_id,))
    followup_row = cursor.fetchone()
    if followup_row and followup_row['follow_up_date']:
        print(f"Follow-up: {followup_row['follow_up_date']}")
    try:
        if lead['skip_until'] and lead['skip_until'] > date.today().isoformat():
            print(f"SKIPPED until {lead['skip_until']}")
    except (IndexError, KeyError):
        pass
    try:
        if lead['new_to_medicare']:
            print(f"*** NEW TO MEDICARE (2x commission) ***")
    except (IndexError, KeyError):
        pass
    try:
        if lead['notes']:
            print(f"Notes: {lead['notes']}")
    except (IndexError, KeyError):
        pass  # Notes column doesn't exist yet

    # Eligibility info
    try:
        if lead['eligible']:
            print("\n--- Eligibility ---")
            print(f"Eligible: {lead['eligible']}")
            print(f"Eligibility: {lead['eligibility']}")
            print(f"Medicaid Level: {lead['medicaid_level']}")
            print(f"LIS: {lead['lis']} (Copay Level: {lead['lis_copay_level']})")
            print(f"Drug Gap: {lead['drug_gap_in_months']} months")

            # Show plan info with contract code
            contract = lead['contract_pbp_segment']
            if contract:
                plan_info = get_plan_info(contract)
                if plan_info:
                    plan_display = plan_info['plan_name']
                    if plan_info.get('plan_type'):
                        plan_display += f" ({plan_info['plan_type']})"
                    print(f"Plan: {plan_display}")
                    if plan_info.get('carrier'):
                        print(f"      Carrier: {plan_info['carrier']}")
                    if plan_info.get('food_card') and plan_info['food_card'] not in ('N/A', None, ''):
                        print(f"      Food Card: {plan_info['food_card']}")
                    if plan_info.get('otc') and plan_info['otc'] not in ('N/A', None, ''):
                        print(f"      OTC: {plan_info['otc']}")
                    print(f"      ({contract})")
                else:
                    # Try async fetch for unknown plans
                    plan_name, is_fetching = get_plan_name(contract)
                    if is_fetching:
                        print(f"Plan: (fetching...) {contract}")
                    else:
                        print(f"Contract: {contract}")

            print(f"CMS Updated: {lead['last_eligibility_check_dt']}")
            if lead['checked_at']:
                print(f"We Checked: {lead['checked_at']}")
    except (IndexError, KeyError):
        pass  # Eligibility columns don't exist yet

    # Get contact history (calls and texts)
    cursor.execute('''
        SELECT call_date, disposition, notes, follow_up_date,
               COALESCE(contact_type, 'call') as contact_type
        FROM call_log
        WHERE lead_id = ?
        ORDER BY call_date DESC
    ''', (lead_id,))

    contacts = cursor.fetchall()
    num_calls = sum(1 for c in contacts if c['contact_type'] == 'call')
    num_texts = sum(1 for c in contacts if c['contact_type'] == 'text')
    print(f"\n--- Contact History ({num_calls} calls, {num_texts} texts) ---")
    if contacts:
        for contact in contacts:
            contact_label = "TEXT" if contact['contact_type'] == 'text' else "CALL"
            print(f"\n  [{contact_label}] {contact['call_date']}")
            print(f"  Disposition: {contact['disposition']}")
            if contact['notes']:
                print(f"  Notes: {contact['notes']}")
            if contact['follow_up_date']:
                print(f"  Follow-up: {contact['follow_up_date']}")
    else:
        print("  No contacts logged yet.")

    conn.close()

def log_call(lead_id, disposition=None, notes=None, follow_up=None):
    conn = get_conn()
    cursor = conn.cursor()

    # Verify lead exists
    cursor.execute('SELECT id, first_name, last_name, phone FROM leads WHERE id = ?', (lead_id,))
    lead = cursor.fetchone()
    if not lead:
        print(f"Lead ID {lead_id} not found.")
        return

    # If no disposition provided, show interactive menu or usage
    if disposition is None:
        print(f"\n=== Logging Call for: {lead['first_name']} {lead['last_name']} ({format_phone(lead['phone'])}) ===\n")

        # Show dispositions
        cursor.execute('SELECT id, name FROM dispositions ORDER BY id')
        dispositions = cursor.fetchall()

        print("Select disposition:")
        for d in dispositions:
            print(f"  {d['id']:>2}. {d['name']}")

        try:
            choice = int(input("\nEnter number: "))
            cursor.execute('SELECT name, is_final FROM dispositions WHERE id = ?', (choice,))
            disp = cursor.fetchone()
            if not disp:
                print("Invalid choice.")
                return

            disposition = disp['name']
            is_final = disp['is_final']

            notes = input("Notes (press Enter to skip): ").strip() or None

            if not is_final:
                follow_up_input = input("Follow-up date (YYYY-MM-DD, press Enter to skip): ").strip()
                if follow_up_input:
                    follow_up = follow_up_input

        except ValueError:
            print("Invalid input.")
            conn.close()
            return
        except EOFError:
            print("\nUse command-line arguments instead:")
            print(f'  python crm.py call {lead_id} "No Answer"')
            print(f'  python crm.py call {lead_id} "Left Voicemail" --notes "Left message about benefits"')
            print(f'  python crm.py call {lead_id} "Callback Requested" --notes "Call back after 5pm" --followup 2026-01-20')
            conn.close()
            return
        except KeyboardInterrupt:
            print("\nCancelled.")
            conn.close()
            return
    else:
        # Validate disposition from command line
        cursor.execute('SELECT name, is_final FROM dispositions WHERE LOWER(name) = LOWER(?)', (disposition,))
        disp = cursor.fetchone()
        if not disp:
            print(f"Invalid disposition: '{disposition}'")
            print("\nValid dispositions:")
            cursor.execute('SELECT name FROM dispositions ORDER BY id')
            for row in cursor.fetchall():
                print(f"  - {row['name']}")
            conn.close()
            return
        disposition = disp['name']  # Use proper casing

    # Insert call log (use localtime instead of UTC)
    cursor.execute('''
        INSERT INTO call_log (lead_id, call_date, disposition, notes, follow_up_date, contact_type)
        VALUES (?, datetime('now', 'localtime'), ?, ?, ?, 'call')
    ''', (lead_id, disposition, notes, follow_up))

    # Update lead status
    cursor.execute('''
        UPDATE leads SET status = ?, updated_at = CURRENT_TIMESTAMP
        WHERE id = ?
    ''', (disposition, lead_id))

    conn.commit()
    print(f"\n[OK] Call logged for {lead['first_name']} {lead['last_name']}")
    print(f"  Disposition: {disposition}")
    if notes:
        print(f"  Notes: {notes}")
    if follow_up:
        print(f"  Follow-up: {follow_up}")

    conn.close()

def log_text(lead_id, message=None):
    """Log a text message sent to a lead."""
    conn = get_conn()
    cursor = conn.cursor()

    # Verify lead exists
    cursor.execute('SELECT id, first_name, last_name, phone FROM leads WHERE id = ?', (lead_id,))
    lead = cursor.fetchone()
    if not lead:
        print(f"Lead ID {lead_id} not found.")
        conn.close()
        return

    # If no message provided, prompt for it
    if message is None:
        print(f"\n=== Logging Text for: {lead['first_name']} {lead['last_name']} ({format_phone(lead['phone'])}) ===\n")
        try:
            message = input("Message sent: ").strip()
            if not message:
                print("No message entered. Cancelled.")
                conn.close()
                return
        except (EOFError, KeyboardInterrupt):
            print("\nCancelled.")
            conn.close()
            return

    # Insert text log
    cursor.execute('''
        INSERT INTO call_log (lead_id, call_date, disposition, notes, contact_type)
        VALUES (?, datetime('now', 'localtime'), 'Text Sent', ?, 'text')
    ''', (lead_id, message))

    conn.commit()
    print(f"\n[OK] Text logged for {lead['first_name']} {lead['last_name']}")
    print(f"  Message: {message}")

    conn.close()

def change_status(lead_id):
    """Change lead status without logging a call."""
    conn = get_conn()
    cursor = conn.cursor()

    # Verify lead exists
    cursor.execute('SELECT id, first_name, last_name, phone, status FROM leads WHERE id = ?', (lead_id,))
    lead = cursor.fetchone()
    if not lead:
        print(f"Lead ID {lead_id} not found.")
        conn.close()
        return

    print(f"\n=== Change Status for: {lead['first_name']} {lead['last_name']} ({format_phone(lead['phone'])}) ===")
    print(f"Current Status: {lead['status'] or 'New'}\n")

    # Show dispositions
    cursor.execute('SELECT id, name FROM dispositions ORDER BY id')
    dispositions = cursor.fetchall()

    print("Select new status:")
    for d in dispositions:
        print(f"  {d['id']:>2}. {d['name']}")

    try:
        choice = int(input("\nEnter number: "))
        cursor.execute('SELECT name FROM dispositions WHERE id = ?', (choice,))
        disp = cursor.fetchone()
        if not disp:
            print("Invalid choice.")
            conn.close()
            return

        new_status = disp['name']

        # Update lead status
        cursor.execute('''
            UPDATE leads SET status = ?, updated_at = CURRENT_TIMESTAMP
            WHERE id = ?
        ''', (new_status, lead_id))

        conn.commit()
        print(f"\n[OK] Status changed for {lead['first_name']} {lead['last_name']}")
        print(f"  {lead['status'] or 'New'} → {new_status}")

    except ValueError:
        print("Invalid input.")
    except EOFError:
        print("\nCancelled.")
    except KeyboardInterrupt:
        print("\nCancelled.")

    conn.close()

def search_leads(query):
    conn = get_conn()
    cursor = conn.cursor()

    if query.isdigit():
        cursor.execute('''
            SELECT id, first_name, last_name, phone, status,
                   street_address1, street_address2, city, state, zip, notes
            FROM leads
            WHERE phone LIKE ?
            ORDER BY last_name, first_name
        ''', (f'%{query}%',))
    else:
        cursor.execute('''
            SELECT id, first_name, last_name, phone, status,
                   street_address1, street_address2, city, state, zip, notes
            FROM leads
            WHERE first_name LIKE ? OR last_name LIKE ? OR phone LIKE ?
               OR street_address1 LIKE ? OR street_address2 LIKE ?
               OR city LIKE ? OR state LIKE ? OR zip LIKE ?
               OR notes LIKE ?
               OR id IN (SELECT lead_id FROM call_log WHERE notes LIKE ?)
            ORDER BY last_name, first_name
        ''', (f'%{query}%', f'%{query}%', f'%{query}%',
              f'%{query}%', f'%{query}%', f'%{query}%', f'%{query}%', f'%{query}%',
              f'%{query}%', f'%{query}%'))

    rows = cursor.fetchall()
    if rows:
        print(f"\n{'ID':<5} {'Name':<20} {'Phone':<14} {'Status':<15} {'Address':<30} {'Notes':<25}")
        print("-" * 112)
        for row in rows:
            name = f"{row['first_name']} {row['last_name']}"[:19]
            addr_parts = [row['street_address1'] or '']
            if row['street_address2']:
                addr_parts.append(row['street_address2'])
            addr_parts.append(f"{row['city']}, {row['state']} {row['zip']}")
            address = ' '.join(addr_parts)[:29]

            # Find matching notes context
            notes_match = ''
            query_lower = query.lower()
            # Check lead notes first
            if row['notes'] and query_lower in row['notes'].lower():
                notes_match = _get_match_context(row['notes'], query)
            else:
                # Check call_log notes
                cursor.execute('''
                    SELECT notes FROM call_log
                    WHERE lead_id = ? AND notes LIKE ?
                    ORDER BY call_date DESC LIMIT 1
                ''', (row['id'], f'%{query}%'))
                cl_row = cursor.fetchone()
                if cl_row and cl_row['notes']:
                    notes_match = _get_match_context(cl_row['notes'], query)

            print(f"{row['id']:<5} {name:<20} {format_phone(row['phone']):<14} {row['status'] or 'New':<15} {address:<30} {notes_match:<25}")
        print(f"\nFound: {len(rows)} leads")
    else:
        print(f"No leads found matching '{query}'")

    conn.close()

def _get_match_context(text, query, context_chars=10):
    """Extract matching text with surrounding context."""
    idx = text.lower().find(query.lower())
    if idx == -1:
        return ''
    start = max(0, idx - context_chars)
    end = min(len(text), idx + len(query) + context_chars)
    snippet = text[start:end]
    if start > 0:
        snippet = '...' + snippet
    if end < len(text):
        snippet = snippet + '...'
    return snippet[:24]

def show_stats():
    conn = get_conn()
    cursor = conn.cursor()

    print("\n=== CRM STATISTICS ===\n")

    # Total leads
    total = cursor.execute('SELECT COUNT(*) FROM leads').fetchone()[0]
    print(f"Total Leads: {total}")

    # By status
    print("\nLeads by Status:")
    cursor.execute('''
        SELECT COALESCE(status, 'New') as status, COUNT(*) as cnt
        FROM leads
        GROUP BY status
        ORDER BY cnt DESC
    ''')
    for row in cursor.fetchall():
        print(f"  {row['status']}: {row['cnt']}")

    # Contact stats (calls and texts)
    total_contacts = cursor.execute('SELECT COUNT(*) FROM call_log').fetchone()[0]
    total_calls = cursor.execute("SELECT COUNT(*) FROM call_log WHERE COALESCE(contact_type, 'call') = 'call'").fetchone()[0]
    total_texts = cursor.execute("SELECT COUNT(*) FROM call_log WHERE contact_type = 'text'").fetchone()[0]
    print(f"\nTotal Contacts: {total_contacts} ({total_calls} calls, {total_texts} texts)")

    if total_contacts > 0:
        print("\nCalls by Disposition:")
        cursor.execute('''
            SELECT disposition, COUNT(*) as cnt
            FROM call_log
            WHERE COALESCE(contact_type, 'call') = 'call'
            GROUP BY disposition
            ORDER BY cnt DESC
        ''')
        for row in cursor.fetchall():
            print(f"  {row['disposition']}: {row['cnt']}")

        # Today's activity
        today_calls = cursor.execute('''
            SELECT COUNT(*) FROM call_log
            WHERE date(call_date) = date('now') AND COALESCE(contact_type, 'call') = 'call'
        ''').fetchone()[0]
        today_texts = cursor.execute('''
            SELECT COUNT(*) FROM call_log
            WHERE date(call_date) = date('now') AND contact_type = 'text'
        ''').fetchone()[0]
        print(f"\nToday: {today_calls} calls, {today_texts} texts")

    conn.close()

def show_dispositions():
    conn = get_conn()
    cursor = conn.cursor()

    print("\n=== AVAILABLE DISPOSITIONS ===\n")
    cursor.execute('SELECT id, name, description, is_final FROM dispositions ORDER BY id')

    for row in cursor.fetchall():
        final = " [FINAL]" if row['is_final'] else ""
        print(f"{row['id']:>2}. {row['name']}{final}")
        print(f"    {row['description']}")

    conn.close()

def show_followups():
    conn = get_conn()
    cursor = conn.cursor()

    cursor.execute('''
        SELECT l.id, l.first_name, l.last_name, l.phone, c.follow_up_date, c.notes
        FROM leads l
        JOIN call_log c ON l.id = c.lead_id
        WHERE c.follow_up_date IS NOT NULL
          AND c.follow_up_date <= date('now')
          AND c.id = (SELECT MAX(id) FROM call_log WHERE lead_id = l.id)
          AND l.status NOT IN ('Do Not Call', 'Wrong Number', 'Disconnected', 'Sale Made', 'Not Interested')
        ORDER BY c.follow_up_date
    ''')

    rows = cursor.fetchall()
    if rows:
        print("\n=== FOLLOW-UPS DUE ===\n")
        print(f"{'ID':<5} {'Name':<25} {'Phone':<14} {'Due Date':<12}")
        print("-" * 58)
        for row in rows:
            name = f"{row['first_name']} {row['last_name']}"
            print(f"{row['id']:<5} {name:<25} {format_phone(row['phone']):<14} {row['follow_up_date']:<12}")
            if row['notes']:
                print(f"      Notes: {row['notes']}")
            print()
        print(f"Total: {len(rows)} follow-ups due")
    else:
        print("No follow-ups due.")

    conn.close()

def list_called():
    """Show active leads that have at least 1 call logged."""
    conn = get_conn()
    cursor = conn.cursor()

    cursor.execute('''
        SELECT l.id, l.first_name, l.last_name, l.phone, l.status,
               COUNT(c.id) as calls,
               MAX(c.call_date) as last_call
        FROM leads l
        JOIN call_log c ON l.id = c.lead_id
        WHERE l.status NOT IN ('Do Not Call', 'Wrong Number', 'Disconnected', 'Sale Made', 'Not Interested')
        GROUP BY l.id
        HAVING calls >= 1
        ORDER BY last_call DESC
    ''')

    rows = cursor.fetchall()
    print(f"\n{'ID':<5} {'Name':<25} {'Phone':<14} {'Status':<15} {'Calls':<6} {'Last Call':<20}")
    print("-" * 90)
    for row in rows:
        name = f"{row['first_name']} {row['last_name']}"[:24]
        last_call = row['last_call'][:19] if row['last_call'] else ''
        print(f"{row['id']:<5} {name:<25} {format_phone(row['phone']):<14} {row['status'] or 'New':<15} {row['calls']:<6} {last_call:<20}")

    print(f"\nTotal: {len(rows)} active leads with calls")
    conn.close()

def list_working():
    """Show leads with 'Working' status."""
    conn = get_conn()
    cursor = conn.cursor()

    cursor.execute('''
        SELECT l.id, l.first_name, l.last_name, l.dob, l.phone, l.notes,
               l.new_to_medicare,
               (SELECT follow_up_date FROM call_log WHERE lead_id = l.id AND follow_up_date IS NOT NULL ORDER BY call_date DESC LIMIT 1) as follow_up
        FROM leads l
        WHERE l.status = 'Working'
        ORDER BY (SELECT MAX(call_date) FROM call_log WHERE lead_id = l.id) DESC
    ''')

    leads = cursor.fetchall()
    if not leads:
        print("No leads currently being worked on.")
        conn.close()
        return

    print(f"\n=== LEADS WE'RE WORKING ON ({len(leads)}) ===\n")

    for lead in leads:
        # Calculate age from DOB
        age_str = ''
        if lead['dob']:
            try:
                dob_clean = lead['dob'].replace(' 12:00AM', '').replace(' 12:00PM', '')
                birth = datetime.strptime(dob_clean, '%b %d %Y')
                today = datetime.today()
                age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
                age_str = f", age {age}"
            except:
                pass

        n2m = ", N2M" if lead['new_to_medicare'] else ""
        followup = f", follow-up: {lead['follow_up']}" if lead['follow_up'] else ""

        # Line 1: id, name, age, phone, n2m, follow-up
        print(f"#{lead['id']} {lead['first_name']} {lead['last_name']}{age_str}, {format_phone(lead['phone'])}{n2m}{followup}")
        print()

        # Line 2: full notes
        if lead['notes']:
            print(f"{lead['notes']}")
            print()

        # Get all call logs for this lead
        cursor.execute('''
            SELECT call_date, disposition, notes, contact_type
            FROM call_log
            WHERE lead_id = ?
            ORDER BY call_date DESC
        ''', (lead['id'],))

        calls = cursor.fetchall()
        for call in calls:
            contact_type = call['contact_type'] or 'call'
            label = "TEXT" if contact_type == 'text' else "CALL"
            date_str = call['call_date'][:16] if call['call_date'] else ''
            notes_str = f" - {call['notes']}" if call['notes'] else ""
            print(f"[{label}] {date_str} {call['disposition']}{notes_str}")
            print()

        print("-" * 60)
        print()

    conn.close()

def list_ntm():
    """Show New to Medicare leads (no plan or Part D only) - 2x commission!"""
    conn = get_conn()
    cursor = conn.cursor()

    cursor.execute('''
        SELECT l.id, l.first_name, l.last_name, l.phone, l.status, l.medicaid_level,
               l.contract_pbp_segment,
               (SELECT COUNT(*) FROM call_log WHERE lead_id = l.id) as calls
        FROM leads l
        WHERE l.new_to_medicare = 1
          AND l.status NOT IN ('Do Not Call', 'Wrong Number', 'Disconnected', 'Sale Made', 'Not Interested')
        ORDER BY
            CASE WHEN l.contract_pbp_segment IS NULL OR l.contract_pbp_segment = '' THEN 0 ELSE 1 END,
            l.id
    ''')

    rows = cursor.fetchall()
    print(f"\n*** NEW TO MEDICARE LEADS (2x Commission!) ***\n")
    print(f"{'ID':<5} {'Name':<20} {'Phone':<14} {'Status':<15} {'Medicaid':<8} {'Current Plan':<12} {'Calls':<5}")
    print("-" * 82)
    for row in rows:
        name = f"{row['first_name']} {row['last_name']}"[:19]
        contract = row['contract_pbp_segment'] or ''
        if not contract:
            plan_display = 'None'
        elif contract.startswith('S'):
            plan_display = 'Part D'
        else:
            plan_display = contract[:11]
        print(f"{row['id']:<5} {name:<20} {format_phone(row['phone']):<14} {row['status'] or 'New':<15} {row['medicaid_level'] or '-':<8} {plan_display:<12} {row['calls']:<5}")

    print(f"\nTotal: {len(rows)} active NTM leads")
    conn.close()

def update_lead(lead_id, phone=None, notes=None, followup=None):
    if not phone and not notes and not followup:
        print("Nothing to update. Use --phone, --notes, and/or --followup")
        return

    conn = get_conn()
    cursor = conn.cursor()

    # Verify lead exists
    cursor.execute('SELECT id, first_name, last_name, phone FROM leads WHERE id = ?', (lead_id,))
    lead = cursor.fetchone()
    if not lead:
        print(f"Lead ID {lead_id} not found.")
        conn.close()
        return

    # Ensure notes column exists (for older databases)
    try:
        cursor.execute('ALTER TABLE leads ADD COLUMN notes TEXT')
        conn.commit()
    except sqlite3.OperationalError:
        pass  # Column already exists

    updates = []
    params = []

    if phone:
        # Strip any formatting from phone
        clean_phone = ''.join(filter(str.isdigit, phone))
        updates.append('phone = ?')
        params.append(clean_phone)

    if notes:
        updates.append('notes = ?')
        params.append(notes)

    updates.append('updated_at = CURRENT_TIMESTAMP')
    params.append(lead_id)

    cursor.execute(f'''
        UPDATE leads SET {', '.join(updates)} WHERE id = ?
    ''', params)

    conn.commit()

    # Update follow-up date on most recent call log entry
    skip_cleared = False
    if followup:
        cursor.execute('''
            UPDATE call_log SET follow_up_date = ?
            WHERE id = (SELECT id FROM call_log WHERE lead_id = ? ORDER BY call_date DESC LIMIT 1)
        ''', (followup, lead_id))
        if cursor.rowcount == 0:
            # No call log exists, create one
            cursor.execute('''
                INSERT INTO call_log (lead_id, call_date, disposition, notes, follow_up_date, contact_type)
                VALUES (?, datetime('now', 'localtime'), 'Callback Requested', 'Follow-up date set', ?, 'call')
            ''', (lead_id, followup))

        # Clear skip_until if followup is on or before the skip date
        cursor.execute('SELECT skip_until FROM leads WHERE id = ?', (lead_id,))
        row = cursor.fetchone()
        if row and row['skip_until'] and followup <= row['skip_until']:
            cursor.execute('UPDATE leads SET skip_until = NULL WHERE id = ?', (lead_id,))
            skip_cleared = True

        conn.commit()

    print(f"\n[OK] Updated {lead['first_name']} {lead['last_name']}")
    if phone:
        print(f"  Phone: {format_phone(phone)}")
    if notes:
        print(f"  Notes: {notes}")
    if followup:
        print(f"  Follow-up: {followup}")
    if skip_cleared:
        print(f"  Skip cleared (was on or after follow-up)")

    conn.close()

def print_help():
    print(__doc__)

def main():
    ensure_schema()  # Ensure database has latest columns

    if len(sys.argv) < 2:
        print_help()
        return

    command = sys.argv[1].lower()

    if command == 'list':
        if '--working' in sys.argv or '-w' in sys.argv:
            list_working()
            return
        show_all = '--all' in sys.argv or '-sa' in sys.argv
        group_by_status = '-s' in sys.argv or '-sa' in sys.argv
        show_checked = '--checked' in sys.argv
        list_leads(show_all, group_by_status, show_checked)
    elif command == 'next':
        get_next_lead()
    elif command == 'skip' and len(sys.argv) >= 3:
        lead_id = int(sys.argv[2])
        days = 7  # default
        if '--days' in sys.argv:
            idx = sys.argv.index('--days')
            if idx + 1 < len(sys.argv):
                days = int(sys.argv[idx + 1])
        skip_lead(lead_id, days)
    elif command == 'view' and len(sys.argv) >= 3:
        view_lead(int(sys.argv[2]))
    elif command == 'call' and len(sys.argv) >= 3:
        lead_id = int(sys.argv[2])
        disposition = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith('--') else None

        # Parse optional --notes and --followup arguments
        notes = None
        follow_up = None
        args = sys.argv[3:]
        for i, arg in enumerate(args):
            if arg == '--notes' and i + 1 < len(args):
                notes = args[i + 1]
            elif arg == '--followup' and i + 1 < len(args):
                follow_up = args[i + 1]

        log_call(lead_id, disposition, notes, follow_up)
    elif command in ('status', 'stat') and len(sys.argv) >= 3:
        change_status(int(sys.argv[2]))
    elif command == 'text' and len(sys.argv) >= 3:
        lead_id = int(sys.argv[2])
        message = ' '.join(sys.argv[3:]) if len(sys.argv) > 3 else None
        log_text(lead_id, message if message else None)
    elif command in ('search', 'sear') and len(sys.argv) >= 3:
        search_leads(' '.join(sys.argv[2:]))
    elif command in ('update', 'upda') and len(sys.argv) >= 3:
        try:
            lead_id = int(sys.argv[2])
        except ValueError:
            print("Usage: python crm.py update <id> --phone <number> --notes <text> --followup <date>")
            print("Example: python crm.py update 26 --phone 440-850-4314")
            print("Example: python crm.py update 23 --followup 2026-02-05")
            return
        phone = None
        notes = None
        followup = None
        args = sys.argv[3:]
        for i, arg in enumerate(args):
            if arg == '--phone' and i + 1 < len(args):
                phone = args[i + 1]
            elif arg == '--notes' and i + 1 < len(args):
                notes = args[i + 1]
            elif arg == '--followup' and i + 1 < len(args):
                followup = args[i + 1]
        update_lead(lead_id, phone, notes, followup)
    elif command == 'stats':
        show_stats()
    elif command in ('dispositions', 'disp'):
        show_dispositions()
    elif command in ('followups', 'foll'):
        show_followups()
    elif command == 'dash':
        list_called()
    elif command == 'n2m':
        list_ntm()
    elif command == 'help':
        print_help()
    else:
        print_help()

if __name__ == '__main__':
    main()
