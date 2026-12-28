# Mini Clinical Data Platform

**Turns messy, private patient records into clean, safe answers.**

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB) ![DuckDB](https://img.shields.io/badge/DuckDB-database-FFC107) ![FastAPI](https://img.shields.io/badge/FastAPI-counts%20only-009688) ![pytest](https://img.shields.io/badge/pytest-260%20tests-0B4DFF)

Dumroo Hackathon 2026 | Problem 3, Healthcare | **Author: Muhammad Jaffer**

[Result](#result) | [How it works](#how-it-works) | [Set up](#set-up) | [Run](#run) | [API](#use-the-api) | [Diagrams](#uml-diagrams) | [Privacy](#privacy) | [Limits](#known-limits) | [Author](#author)

## Result

> How many patients aged 18 or over when they started metformin, with type 2 diabetes, had at least one HbA1c
> above 5.7% after their first metformin date?

### 66 patients

A second program, which reads the raw files and shares no code with the pipeline, gives the same answer.

![The answer and the independent check](docs/images/answer.png)

## How it works

```mermaid
flowchart LR
    A[4 CSV files] --> B[Load] --> C[Validate] --> D[Clean] --> E[Pseudonymise] --> F[(Private database)] --> G[Counts of 10 or more]
```

| Step | What it does | Rows after |
|---|---|---:|
| **Load** | Reads all four files as text, in memory | 1,891,032 |
| **Validate** | Rejects rows that cannot be trusted, with a reason | 1,891,032 |
| **Clean** | Removes repeats and fixes dates, units and drug names | 1,889,783 |
| **Pseudonymise** | Replaces IDs, shifts dates and saves the private database | 1,843,429 |
| **Query** | Returns counts of 10 or more, and nothing else | |

Every removed row is logged, and the run stops if the numbers do not add up.

![Rows after each step and what each rule did](docs/images/pipeline.png)

## Set up

You need Python 3.11 or newer and about 2 GB of free memory.

**Windows (PowerShell)**

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
```

**Mac or Linux**

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Unzip the data outside this folder and never commit it.

## Run

On Mac or Linux, use `.venv/bin/python` in place of `.\.venv\Scripts\python`.

| Command | What it does |
|---|---|
| `.\.venv\Scripts\python run.py --data <folder>` | Runs the pipeline and prints the answer |
| `.\.venv\Scripts\python crosscheck.py --data <folder>` | Checks the answer with a separate program |
| `.\.venv\Scripts\python demo.py --data <folder>` | Shows everything, including bad inputs and API attacks |
| `.\.venv\Scripts\python -m pytest -q` | Runs the tests, which use made-up data only |

`run.py` writes two files to `out/`:

- `clinical.duckdb` is the private database.
- `removed_rows.csv` gives the file, position and reason for every removed row, never its contents.

## Use the API

Run the pipeline first, then start the server:

```powershell
.\.venv\Scripts\python -m uvicorn pipeline.api:app
```

Open `http://127.0.0.1:8000/patients/count?lab=4548-4&lab_above=5.7`

| Filter | Meaning | Example |
|---|---|---|
| `diagnosis` | SNOMED code | `44054006` |
| `drug` | Generic name | `metformin` |
| `lab` | LOINC code | `4548-4` |
| `lab_above`, `lab_below` | Limits for that lab test | `5.7` |

| Status | Meaning |
|---|---|
| 200 | The count, always 10 or more |
| 403 | Refused: fewer than 10 patients match |
| 422 | Rejected: not one of the allowed filters |

## Secret key

Made-up IDs depend on a secret key. The first run creates it in `.clinical_pipeline/secret.key` in your home
folder, outside this repo. To use your own, set `CLINICAL_KEY` to 32 characters or more. A new key gives new IDs.

## Project structure

| File | Job |
|---|---|
| `run.py`, `report.py` | Run the steps in order, and print the results |
| `pipeline/load.py` | Read the CSV files as text, in memory |
| `pipeline/validate.py` | Reject bad rows. `RULES` has one line per reason |
| `pipeline/clean.py`, `drugs.py` | Fix repeats, dates, units and drug names |
| `pipeline/pseudonymise.py` | Replace IDs, shift dates and save the database |
| `pipeline/query.py`, `api.py` | Count patients, and refuse small groups |
| `pipeline/audit.py` | Record what happened to each row |
| `reference/` | Approved units, text results, drugs and brands |
| `crosscheck.py`, `demo.py` | The independent check, and the demo |

## UML diagrams

**Running the pipeline:** what happens, in order, after one command.

![Sequence diagram of the pipeline](docs/UML%20Diagrams/Sequence%20Pipeline.png)

**Asking the API:** when a question is answered (200), refused (403) or rejected (422).

![Sequence diagram of the API](docs/UML%20Diagrams/Sequence%20Api.png)

**The private database:** every ID is made up, every date is shifted, and there is no birth date.

![Database diagram](docs/UML%20Diagrams/Database.png)

| More diagrams | What it shows |
|---|---|
| [Use case](docs/UML%20Diagrams/Use%20Case%20Diagram.png) | Who uses the system, and what is blocked |
| [Components](docs/UML%20Diagrams/Components.png) | How the files depend on each other |
| [Classes](docs/UML%20Diagrams/Classes.png) | The classes and main functions |
| [Activity](docs/UML%20Diagrams/Activity%20Diagram.png) | The journey of one lab result |

## Bad inputs

The demo adds six bad rows to ten made-up patients who should count. All six are removed, and the answer stays 10.

![Six bad rows, each removed with a reason](docs/images/bad_inputs.png)

The API answers questions about large groups and refuses attempts to single someone out.

![API questions and attacks](docs/images/api.png)

## Privacy

- **Made-up IDs:** names, addresses and ID numbers are replaced using HMAC and a secret key.
- **Shifted dates:** each patient's dates move by one secret offset. Age is worked out first, so the answer cannot
  change.
- **Hidden clues removed:** two scores that together nearly reveal a patient's age are left out.
- **Small groups refused:** any count under 10 gets the same refusal, even zero.

## Known limits

- The database is pseudonymised, not anonymous. Share the API, not the file.
- Two allowed counts can still be subtracted to reveal a small group. The design note explains the defences.
- The API has no login, so it is for local use only.

## More

- [Design note](DESIGN.md): decisions, limits and what was left out
- [AI log](AI_LOG.md): how AI was used, and what it got wrong

## Data

Coherent Data Set, MITRE, CC BY 4.0. All patients are synthetic, and no data is stored in this repo.

## Author

**Muhammad Jaffer**

- Email: m.jaffer2904@gmail.com

Built with AI assistance. See the [AI log](AI_LOG.md).
