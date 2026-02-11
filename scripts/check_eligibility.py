#!/usr/bin/env python3
"""
Check eligibility for leads via statira.medstar.agency API.
Processes leads in batches of 2 due to slow server response.

Usage:
    python3 check_eligibility.py          # Check only unchecked leads
    python3 check_eligibility.py --all    # Re-check all leads
    python3 check_eligibility.py 5 12 27  # Check specific leads by ID
"""

import re
import sys
import json
import time
import sqlite3
import requests

from datetime import datetime

DB_PATH = 'leads_crm.db'
API_URL = 'https://statira.medstar.agency/upload'

def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn

def format_dob_for_api(dob):
    """Convert DOB from 'May 28 1953 12:00AM' to 'MM/DD/YYYY'"""
    if not dob:
        return ''

    dob_clean = dob.replace(' 12:00AM', '').replace(' 12:00PM', '').replace('  ', ' ')
    dob_parsed = datetime.strptime(dob_clean.strip(), '%b %d %Y')
    return dob_parsed.strftime('%m/%d/%Y')

def parse_html_response(html):
    """Parse the HTML response to extract eligibility data for each record."""
    records = []

    # Find all record headers
    record_matches = re.findall(r'<h3>Record \d+: ([^<]+)</h3>', html)

    # Split by record headers to get content for each
    parts = re.split(r'<h3>Record \d+: [^<]+</h3>', html)

    for i, name in enumerate(record_matches):
        if i + 1 < len(parts):
            content = parts[i + 1]
            record = {'api_name': name.strip()}

            # Extract key-value pairs from <dt>/<dd> tags
            pairs = re.findall(r'<dt>([^<]+)</dt><dd><code>([^<]*)</code></dd>', content)
            for key, value in pairs:
                record[key] = value

            records.append(record)

    return records

def check_eligibility_batch(leads):
    """Send a batch of leads to the API and return results."""
    # Calculate PED as first of next month
    today = datetime.now()
    if today.month == 12:
        ped = datetime(today.year + 1, 1, 1).strftime('%m/%d/%Y')
    else:
        ped = datetime(today.year, today.month + 1, 1).strftime('%m/%d/%Y')

    # Create CSV content
    csv_lines = ['First Name,Last Name,DOB,MBI,Medicaid,PED']
    for lead in leads:
        dob = format_dob_for_api(lead['dob'])
        csv_lines.append(f"{lead['first_name']},{lead['last_name']},{dob},{lead['mbi']},{lead['medicaid_number']},{ped}")

    csv_content = '\r\n'.join(csv_lines) + '\r\n'

    # Prepare multipart form data
    files = {
        'file': ('leads_batch.csv', csv_content, 'text/csv'),
    }
    data = {
        'parse': 'on',
        'anthem': 'on',
        'paste': '',
    }

    headers = {
        'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64; rv:146.0) Gecko/20100101 Firefox/146.0',
        'Accept': '*/*',
        'HX-Request': 'true',
        'HX-Target': 'results_content',
        'Origin': 'https://statira.medstar.agency',
        'Referer': 'https://statira.medstar.agency/',
    }

    try:
        response = requests.post(API_URL, files=files, data=data, headers=headers, timeout=120)
        response.raise_for_status()
        return parse_html_response(response.text)
    except Exception as e:
        print(f"  Error: {e}")
        return []

def compare_names(local_name, api_name):
    """Compare names and return differences if any."""
    local_upper = local_name.upper()
    if local_upper != api_name:
        return f"Local: '{local_name}' vs API: '{api_name}'"
    return None

def main():
    check_all = '--all' in sys.argv
    lead_ids = [arg for arg in sys.argv[1:] if arg.isdigit()]

    conn = get_conn()
    cursor = conn.cursor()

    # Get leads to check
    if lead_ids:
        placeholders = ','.join('?' * len(lead_ids))
        cursor.execute(f'''
            SELECT id, first_name, last_name, dob, mbi, medicaid_number
            FROM leads
            WHERE id IN ({placeholders})
            ORDER BY id
        ''', lead_ids)
    elif check_all:
        cursor.execute('''
            SELECT id, first_name, last_name, dob, mbi, medicaid_number
            FROM leads
            ORDER BY id
        ''')
    else:
        cursor.execute('''
            SELECT id, first_name, last_name, dob, mbi, medicaid_number
            FROM leads
            WHERE checked_at IS NULL
            ORDER BY id
        ''')

    leads = cursor.fetchall()
    total = len(leads)
    print(f"Found {total} leads to check\n")

    name_differences = []
    batch_size = 2

    for i in range(0, total, batch_size):
        batch = leads[i:i+batch_size]
        batch_num = (i // batch_size) + 1
        total_batches = (total + batch_size - 1) // batch_size

        print(f"Processing batch {batch_num}/{total_batches} (leads {i+1}-{min(i+batch_size, total)})...")

        results = check_eligibility_batch(batch)

        if len(results) != len(batch):
            print(f"  Warning: Expected {len(batch)} results, got {len(results)}")

        # Match results to leads and update database
        for j, lead in enumerate(batch):
            if j < len(results):
                result = results[j]

                # Compare names
                local_name = f"{lead['first_name']} {lead['last_name']}"
                name_diff = compare_names(local_name, result.get('api_name', ''))
                if name_diff:
                    name_differences.append(f"Lead #{lead['id']}: {name_diff}")

                # Update database
                # last_eligibility_check_dt = CMS date (from API)
                # checked_at = when we ran this check
                cursor.execute('''
                    UPDATE leads SET
                        eligible = ?,
                        eligibility = ?,
                        lis = ?,
                        lis_copay_level = ?,
                        drug_gap_in_months = ?,
                        contract_pbp_segment = ?,
                        last_eligibility_check_dt = ?,
                        medicaid_level = ?,
                        checked_at = ?
                    WHERE id = ?
                ''', (
                    result.get('eligible', ''),
                    result.get('eligibility', ''),
                    result.get('lis', ''),
                    result.get('lisCopayLevel', ''),
                    result.get('drugGapInMonths', ''),
                    result.get('contractPbpSegment', ''),
                    result.get('lastEligibilityCheckDt', ''),
                    result.get('medicaidLevel', ''),
                    datetime.now().strftime('%Y-%m-%d'),
                    lead['id']
                ))

                eligible = result.get('eligible', 'N/A')
                medicaid_level = result.get('medicaidLevel', 'N/A')
                print(f"  #{lead['id']} {lead['first_name']} {lead['last_name']}: eligible={eligible}, medicaidLevel={medicaid_level}")

                # Show full response for single lead inspection
                if len(lead_ids) == 1:
                    print(f"\nFull API response:\n{json.dumps(result, indent=2)}")
            else:
                print(f"  #{lead['id']} {lead['first_name']} {lead['last_name']}: No result")

        conn.commit()

        # Small delay between batches to be nice to the server
        if i + batch_size < total:
            time.sleep(1)

    conn.close()

    print(f"\n{'='*50}")
    print("COMPLETE")
    print(f"{'='*50}")

    if name_differences:
        print(f"\nName differences found ({len(name_differences)}):")
        for diff in name_differences:
            print(f"  {diff}")
    else:
        print("\nNo name differences found.")

if __name__ == '__main__':
    main()
