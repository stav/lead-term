# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Medical Sales CRM - A Python CLI tool for managing Medicaid insurance enrollment leads. Tracks leads, call history, and follow-up activities for sales representatives.

## Commands

```bash
# Install dependencies
pip3 install pandas

# Initialize database from Excel file (run once)
python3 scripts/create_crm.py

# CLI usage
python3 crm.py list              # List all active leads
python3 crm.py next              # Get next prioritized lead to call
python3 crm.py view <id>         # View lead details and call history
python3 crm.py call <id>         # Log a call with disposition
python3 crm.py search <term>     # Search by name or phone
python3 crm.py update <id>       # Update lead info (--phone, --notes)
python3 crm.py stats             # Show call statistics
python3 crm.py dispositions      # List available call dispositions
python3 crm.py followups         # Show leads needing follow-up

# Check eligibility for new leads via Statira API
python3 scripts/check_eligibility.py
```

## Architecture

**Files:**
- `scripts/create_crm.py` - Database initialization, imports leads from `leads.xlsx` into SQLite
- `crm.py` - Main CLI application with all commands
- `scripts/check_eligibility.py` - Checks lead eligibility via statira.medstar.agency API
- `leads_crm.db` - SQLite database (generated)

**Database Schema:**
- `leads` - Core lead data (name, phone, medicaid_number, mbi, address, status)
- `call_log` - Call history (lead_id, disposition, notes, follow_up_date)
- `dispositions` - Reference table with 12 built-in dispositions (7 non-final, 5 final)
- `lead_summary` - View combining lead info with call counts

**Lead Priority System:**
The `next` command prioritizes: new leads (never called) → callback requests → least recently called

**Status Flow:**
Dispositions marked `is_final=1` (Not Interested, Wrong Number, Disconnected, Do Not Call, Sale Made) remove leads from active list.
