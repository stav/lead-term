import sqlite3
import pandas as pd
from datetime import datetime

# Read the Excel file
df = pd.read_excel('leads.xlsx')

# Connect to SQLite database (creates it if it doesn't exist)
conn = sqlite3.connect('leads_crm.db')
cursor = conn.cursor()

# Create leads table
cursor.execute('''
CREATE TABLE IF NOT EXISTS leads (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    medicaid_number TEXT,
    mbi TEXT,
    first_name TEXT,
    last_name TEXT,
    dob TEXT,
    street_address1 TEXT,
    street_address2 TEXT,
    city TEXT,
    county TEXT,
    state TEXT,
    zip TEXT,
    email TEXT,
    phone TEXT,
    agent_name TEXT,
    agent_npn TEXT,
    fmo TEXT,
    status TEXT DEFAULT 'New',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    ai_sentiment TEXT,
    ai_likelihood TEXT,
    ai_summary TEXT,
    ai_analyzed_at TIMESTAMP
)
''')

# Create call_log table to track each call attempt
cursor.execute('''
CREATE TABLE IF NOT EXISTS call_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    lead_id INTEGER NOT NULL,
    call_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    disposition TEXT NOT NULL,
    notes TEXT,
    follow_up_date DATE,
    FOREIGN KEY (lead_id) REFERENCES leads(id)
)
''')

# Create dispositions reference table
cursor.execute('''
CREATE TABLE IF NOT EXISTS dispositions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT UNIQUE NOT NULL,
    description TEXT,
    is_final BOOLEAN DEFAULT 0
)
''')

# Insert common dispositions
dispositions = [
    ('No Answer', 'Call was not answered', 0),
    ('Left Voicemail', 'Left a voicemail message', 0),
    ('Callback Requested', 'Person requested a callback', 0),
    ('Not Interested', 'Person declined offer', 1),
    ('Wrong Number', 'Phone number is incorrect', 1),
    ('Disconnected', 'Phone number is disconnected', 1),
    ('Do Not Call', 'Requested to be removed from list', 1),
    ('Appointment Set', 'Scheduled an appointment', 0),
    ('Sale Made', 'Successfully completed sale', 1),
    ('Needs Follow-up', 'Requires additional follow-up', 0),
    ('Busy', 'Line was busy', 0),
    ('Hung Up', 'Person hung up during call', 0),
]

cursor.executemany('''
    INSERT OR IGNORE INTO dispositions (name, description, is_final)
    VALUES (?, ?, ?)
''', dispositions)

# Import leads from Excel
for _, row in df.iterrows():
    cursor.execute('''
        INSERT INTO leads (
            medicaid_number, mbi, first_name, last_name, dob,
            street_address1, street_address2, city, county, state, zip,
            email, phone, agent_name, agent_npn, fmo
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ''', (
        str(row['Medicaid Number']),
        row['MBI'],
        row['First Name'],
        row['Last Name'],
        row['DOB'],
        row['Street Address1'],
        row['Street Address2'] if pd.notna(row['Street Address2']) else None,
        row['City'],
        row['County'],
        row['State'],
        str(row['Zip']),
        row['Email'] if pd.notna(row['Email']) else None,
        str(int(row['Phone'])) if pd.notna(row['Phone']) else None,
        row['Agent Name'] if pd.notna(row['Agent Name']) else None,
        str(row['Agent NPN #']) if pd.notna(row['Agent NPN #']) else None,
        row['FMO']
    ))

# Create indexes for better query performance
cursor.execute('CREATE INDEX IF NOT EXISTS idx_leads_phone ON leads(phone)')
cursor.execute('CREATE INDEX IF NOT EXISTS idx_leads_status ON leads(status)')
cursor.execute('CREATE INDEX IF NOT EXISTS idx_call_log_lead_id ON call_log(lead_id)')
cursor.execute('CREATE INDEX IF NOT EXISTS idx_call_log_date ON call_log(call_date)')

# Create a view for easy lead overview with call history
cursor.execute('''
CREATE VIEW IF NOT EXISTS lead_summary AS
SELECT
    l.id,
    l.first_name || ' ' || l.last_name AS full_name,
    l.phone,
    l.city,
    l.status,
    COUNT(c.id) AS total_calls,
    MAX(c.call_date) AS last_call_date,
    (SELECT disposition FROM call_log WHERE lead_id = l.id ORDER BY call_date DESC LIMIT 1) AS last_disposition
FROM leads l
LEFT JOIN call_log c ON l.id = c.lead_id
GROUP BY l.id
''')

conn.commit()

# Print summary
print("=== CRM Database Created Successfully ===")
print(f"\nLeads imported: {cursor.execute('SELECT COUNT(*) FROM leads').fetchone()[0]}")
print(f"Dispositions available: {cursor.execute('SELECT COUNT(*) FROM dispositions').fetchone()[0]}")

print("\n=== Available Dispositions ===")
for row in cursor.execute('SELECT name, description, is_final FROM dispositions'):
    final = " (Final)" if row[2] else ""
    print(f"  - {row[0]}: {row[1]}{final}")

print("\n=== Sample Leads ===")
for row in cursor.execute('SELECT id, first_name, last_name, phone FROM leads LIMIT 5'):
    print(f"  ID {row[0]}: {row[1]} {row[2]} - {row[3]}")

conn.close()
print("\nDatabase saved as: leads_crm.db")
