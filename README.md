# MindTrace AI

MindTrace is a local, explainable logic workspace. It uses only Python's standard library, so it runs offline with Python 3.10+.

## Run

Open a terminal in the cloned repository folder and run:

```powershell
python app.py
```

Open http://127.0.0.1:8000. SQLite data is stored in `mindtrace.sqlite3` beside the app and is created automatically.

## Reasoning scope

- Forward chaining supports predicate facts and rules with variables, repeated-variable unification, and chained inference.
- Resolution is a separate propositional engine. Enter expressions using `AND`, `OR`, `NOT`, `->`, `<->`, and parentheses. It converts to CNF and uses refutation resolution.
- Natural language works through a deliberately small deterministic parser. It maps the included demo questions and simple yes/no patterns to the stored concepts; it does not call an LLM or guess when the meaning is unclear.
- The shipped UI includes questions, knowledge editing, inference trace, what-if runs, history, challenge questions, and data-backed summary counts.

This is an educational logic system, not a diagnostic or decision-making service. It does not implement first-order resolution, authentication, multi-user isolation, or the full analytics/graph/report features from the project brief.
