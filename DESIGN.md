# Design note

**Answer: 66 patients.** A separate program that shares no code also gives 66.

**Design.** Five small steps in Python and DuckDB. Raw rows stay in memory; only the private database is
saved. Bad rows are logged by position and reason, never by content. The run fails if a row disappears
without being logged.

**Main data decisions**

- Removed 1,249 exact repeats. Kept 66 prescriptions that differ only in cost.
- Protein and globulin have swapped unit labels in 12,773 lab panels. The size of the value decides the fix.
- Dates stay as written. Ambiguous ones such as 03/04/2020 are rejected.
- HbA1c in another unit, or outside 2 to 20%, is rejected rather than guessed.

**Privacy**

- IDs use HMAC with a key kept outside the repo. A plain hash of an SSN could be guessed.
- Each patient's dates move by one secret offset. Age is calculated first, because leap years can change it
  by one after shifting. Ages over 90 are saved as 90.
- QALY and DALY rows are removed: added together they nearly give a patient's age.
- Text, codes and drug names must match a known list or format, or be common enough to share.

**When several allowed counts reveal one person.** Refusing counts under 10 is not enough. Two allowed counts,
one slightly broader than the other, can be subtracted to reveal a tiny group. I would:
(1) refuse a query whose patients differ from an earlier one by 1 to 9; (2) allow only fixed lab limits;
(3) add small random noise, always the same for the same query so it cannot be averaged away; (4) give each
user a query budget. Users can share answers, so noise matters most.

**Limits**

- The database is pseudonymised, not anonymous: gaps between dates remain, and it holds sensitive facts such as
  HIV status. Share the API, not the file.
- The API has no login or rate limit. It is for local use.
- Codes are checked by format only, so a 9-digit ID could pass as a SNOMED code.
- Drug names were not checked against RxNorm.

**Left out:** location, race, ethnicity, birth date, payer and costs (not needed); a web page and login (time);
code for the multi-query attack (the brief asks for writing only).

**AI log summary.** Claude profiled the data and wrote the tests, code and this draft. *It got wrong:* it missed
the protein units at first, kept unsafe free text, missed "metformin" without a strength, and used an undeclared
library that broke a clean install. *I rejected* building everything in one go and
asked for test-first stages. *A second AI review* led to stricter text, gender and code rules, and to no longer
saving values of unlisted lab tests.
