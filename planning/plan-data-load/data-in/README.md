# Planning Data In

This is the existing Data In example. It uses the legacy generated API packages and demonstrates adding rows and values to a plan.

From this directory, install the pinned dependencies and run the sample:

```bash
pip install -r requirements.txt
python main.py
```

Configuration is read from the shared `.env` file in the parent `plan-data-load` directory. See the script and [Visier Data In documentation](https://docs.visier.com/developer/Default.htm#cshid=1042) for the required settings and input format.

The sample reads shared upload defaults `METHOD` and `CALCULATION` from the parent `.env` file; defaults are `SKIP_ERRORS` and `NONE`. Override either value for one run with `--method` or `--calculation`, for example `python main.py --method SKIP_ERRORS --calculation NONE`. CLI values take precedence. The sample keeps its automatic `VALIDATE` preflight before the final upload. If its missing-row flow runs, it passes the selected method unchanged to the row-add endpoint as well.
