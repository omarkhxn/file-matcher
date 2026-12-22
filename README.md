# File Matcher

**Put in two lists that should agree. See what's missing and what's different.**

### [Open it and try it](https://omarkhxn.github.io/file-matcher/)
Press "Try it with an example". Nothing to install, and your files are never uploaded anywhere.

![File Matcher](docs/screen.png)

## Why I made it
Every business has two lists that should match: sales and bank payments, orders and invoices, bookings and receipts. Checking them by hand is slow and people miss things.

## What it does
- Lines the two files up by order or invoice number
- Shows what matches, what has a different amount, and what is only in one file
- Explains the gap between the two totals, to the penny
- Asks which numbers to compare when there is more than one, and tells you if another column differs too
- Answers questions, like "What is missing from file 2?"
- **SQL:** the same comparison written in SQL, in `sql/match.sql`

## How I know it works
The example bank file has 15 problems hidden in it on purpose. The tool finds all 15 and nothing else.

## What it can't do
The two files need a reference in common. It can't match "J Smith" to "John Smith".

## Made with AI
I made this with Claude, an AI assistant. I chose what it should do, and Claude wrote the code and the tests. AI makes mistakes, so nothing here counts as working until a test says so.

**Files:** `matcher.py` has the rules, `readers.py` opens the files, `app.py` is the screen. To run it yourself: `pip install -r requirements.txt`, then `streamlit run app.py`. The example shop is made up.
