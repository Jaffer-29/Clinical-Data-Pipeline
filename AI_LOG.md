# AI log

Only things that really happened are listed. "AI" means Claude (Opus 5.6), which wrote the code, tests and
documents. A second AI reviewed the work between stages. "I" means me.

## Summary

| | |
|---|---|
| **Used AI for** | Profiling the data, tests, code, the cross-check, the demo and these documents |
| **Biggest mistakes** | Missed the protein units, kept unsafe text, broke a clean install, printed a revealing example |
| **I rejected** | Building everything in one go. I asked for test-first stages with approval stops |
| **Second AI review led to** | Stricter drug, gender, text, code and lab value rules, and a safer design note |

## Planning

- AI profiled the four files and proposed the rules. I approved five decisions.
- **Mistake:** AI's first profiling script crashed on an invalid SQL `GROUP BY`. It was fixed and re-run.
- **I changed the plan:** AI wanted to build everything in one go. I asked for test-first stages instead.

## Stage 1: load

- **Mistake:** AI assumed DuckDB logs every kind of bad line. A test showed that mixed line endings crash it.
  The run now stops with a clear message that contains no data.
- AI rejected DuckDB's lenient mode, because it silently accepts lines with extra columns.
- AI added a line count check, because a stray quote can hide the lines after it.

## Stage 2: validate

- **Mistake:** AI's first data report missed that total protein (2885-2) is labelled g/dL but holds g/L values.
  The label is swapped with globulin in the same 12,773 lab panels.
- AI decided to reject `NaN` and `inf`, because SQL treats `NaN > 5.7` as true.
- AI decided to reject HbA1c outside 2 to 20, to catch mmol/mol values labelled as %.

## Stage 3: clean

- **Mistake:** AI used a DuckDB shorthand that is not allowed in that place, and 18 tests failed. A plain column
  list replaced it.
- Units are fixed by code, label and size of value. Trusting the label alone would have made globulin 10 times
  too small.
- AI read through all 164 drug names and found no errors. They have not been checked against RxNorm.
- Separate plain Python recounted the main rules from the raw files and matched.

## Second review, before stage 4

- **Found by the second AI:** drug names without a strength were not recognised, any gender text was accepted,
  and short free text was kept even though it could contain a name.
- I asked for the fixes. AI wrote failing tests first (23 failed), then fixed them.
- **Mistakes while fixing:** an ambiguous SQL column, and glipizide missing from the drug list.

## Stage 4: pseudonymise

- AI noticed that QALY plus DALY nearly gives a patient's age, and recommended removing those rows. I told it to
  continue without objecting, so it removed them.
- Age is calculated before dates are shifted. In AI's simulation of made-up patients within about two days of
  turning 18, about 6% changed between adult and minor when age was calculated afterwards.
- Rows are saved in the order of their made-up IDs, because file order would link back to the raw rows.

## Stage 5: count API

- **Mistake:** a repeated filter (`drug=a&drug=b`) silently used only the last one. AI's own test caught it, and
  the API now rejects it.
- Unknown names, zero matches and 1 to 9 matches all get the same refusal.

## Second review, before stage 6

- **Found by the second AI:** a name or ID could still be saved through the CODE column, or as the value of a lab
  test that is not on our list. I asked for the fixes, and both are closed, tests first.
- AI suggested keeping the research answer out of the API, so only the scripts print it.

## Stage 6: answer and cross-check

- AI wrote the cross-check from the brief in plain Python. It gives 66, the same as the pipeline.
- Both programs agree on 20 random messy folders. AI wrote both, so a shared misreading is still possible.
- AI broke the code on purpose in nine ways, and the tests caught all nine.

## Stage 7: documents and final tidy-up

- **Mistake:** the code failed on a clean install, because DuckDB needs `numpy` to call Python functions and it was
  not in `requirements.txt`. AI rewrote that step without it. The saved database is identical.
- **Mistake, found by the second AI:** the design note printed two real counts whose difference gave a group under
  10. The numbers were removed, along with a README example that returned one of them.
- I asked for clearer output and documents. AI moved all printing into `report.py`, with tests. The files in
  `pipeline/` did not change.
