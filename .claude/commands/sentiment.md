# Sentiment Analysis Skill

Analyze leads and update their AI sentiment fields in the database.

## Instructions

1. Query the database for leads that need analysis. Use this SQL:
```sql
SELECT l.id, l.first_name, l.last_name, l.phone, l.status, l.notes, l.new_to_medicare,
       l.city, l.county, l.contract_pbp_segment, l.ai_analyzed_at
FROM leads l
WHERE l.status = 'Working'
   OR (l.status NOT IN ('Do Not Call', 'Wrong Number', 'Disconnected', 'Sale Made', 'Not Interested')
       AND EXISTS (SELECT 1 FROM call_log WHERE lead_id = l.id))
ORDER BY l.ai_analyzed_at ASC NULLS FIRST
```

2. For each lead, get their contact history:
```sql
SELECT call_date, disposition, notes, contact_type
FROM call_log WHERE lead_id = ? ORDER BY call_date ASC
```

3. Analyze each lead and determine:
   - **ai_sentiment**: One of: warm, interested, neutral, skeptical, cold, hostile
   - **ai_likelihood**: One of: high, medium, low
   - **ai_summary**: 1-2 sentence summary of the lead's situation and recommended next action

4. Update the database for each lead:
```sql
UPDATE leads SET
    ai_sentiment = ?,
    ai_likelihood = ?,
    ai_summary = ?,
    ai_analyzed_at = datetime('now', 'localtime')
WHERE id = ?
```

5. After processing all leads, show a summary table with: ID, Name, Sentiment, Likelihood, Summary

## Usage

Run `/sentiment` to analyze all eligible leads, or `/sentiment <id>` to analyze a specific lead.

The database path is: leads_crm.db
