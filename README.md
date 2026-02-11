# Medical Sales CRM

A Python CLI tool for managing Medicaid insurance enrollment leads. Tracks leads, call/text history, and follow-up activities for sales representatives.

## Requirements

- Python 3.x
- pandas (`pip install pandas`)

## Setup

1. Install dependencies:

   ```bash
   pip install pandas
   ```

2. Place your leads data in `leads.xlsx` with the following columns:
   - Medicaid Number, MBI, First Name, Last Name, DOB
   - Street Address1, Street Address2, City, County, State, Zip
   - Email, Phone, Agent Name, Agent NPN #, FMO

3. Initialize the database:

   ```bash
   python scripts/create_crm.py
   ```

## Usage

### List Leads

```bash
python crm.py list              # List active leads
python crm.py list --all        # Include finalized leads
python crm.py list -s           # Group by status
```

### Get Next Lead to Call

```bash
python crm.py next
```

Prioritizes: New leads → Callback requests → Least recently called

### View Lead Details

```bash
python crm.py view <id>
```

### Log a Call

```bash
python crm.py call <id>                                    # Interactive mode
python crm.py call <id> "No Answer"                        # Quick log
python crm.py call <id> "Callback Requested" --notes "Call after 5pm" --followup 2026-01-25
```

### Log a Text

```bash
python crm.py text <id>                    # Interactive mode
python crm.py text <id> "Sent intro text"  # Quick log
```

### Change Status (without logging a call)

```bash
python crm.py status <id>
```

### Search Leads

```bash
python crm.py search <name, phone, address, or notes>
```

### Update Lead Info

```bash
python crm.py update <id> --phone 555-123-4567
python crm.py update <id> --notes "Prefers morning calls"
```

### View Statistics

```bash
python crm.py stats
```

### List Available Dispositions

```bash
python crm.py dispositions
```

### View Follow-ups Due

```bash
python crm.py followups
```

### Check Eligibility

```bash
python scripts/check_eligibility.py
```

Checks eligibility for all leads without eligibility data via the Statira API (statira.medstar.agency). Populates:
- Eligible (True/False)
- Eligibility type (dsnp, etc.)
- Medicaid Level (QMB+, SLMB+, FBDE, etc.)
- LIS status and copay level
- Drug gap in months
- Current plan/carrier info

Processes leads in batches of 2 due to server response time.

### Dashboard (Active Leads with Calls)

```bash
python crm.py dash
```

## Dispositions

| Disposition | Description | Final? |
| ----------- | ----------- | ------ |
| No Answer | Call was not answered | No |
| Left Voicemail | Left a voicemail message | No |
| Callback Requested | Person requested a callback | No |
| Busy | Line was busy | No |
| Hung Up | Person hung up during call | No |
| Appointment Set | Scheduled an appointment | No |
| Needs Follow-up | Requires additional follow-up | No |
| Not Interested | Person declined offer | Yes |
| Wrong Number | Phone number is incorrect | Yes |
| Disconnected | Phone number is disconnected | Yes |
| Do Not Call | Requested to be removed from list | Yes |
| Sale Made | Successfully completed sale | Yes |

Leads with **final** dispositions are removed from the active list.

## Database Schema

- **leads** - Core lead data (name, phone, medicaid_number, mbi, address, status)
- **call_log** - Contact history (lead_id, disposition, notes, follow_up_date, contact_type)
- **dispositions** - Reference table with built-in dispositions
- **lead_summary** - View combining lead info with call counts

## Files

- `crm.py` - Main CLI application
- `scripts/create_crm.py` - Database initialization script
- `scripts/check_eligibility.py` - Eligibility checker via Statira API
- `leads.xlsx` - Source data (required for initialization)
- `leads_crm.db` - SQLite database (generated)
