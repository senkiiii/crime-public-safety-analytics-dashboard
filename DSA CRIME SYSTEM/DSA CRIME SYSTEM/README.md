# DSA CRIME SYSTEM

Defense-ready Flask-based CrimeWatch Analytics System for crime record management, data quality inspection, historical trend analysis, forecasting, anomaly detection, hotspot ranking, crime profiling, and CSV report generation.

## Finalized Improvements

1. **Data Quality Summary before analytics**
   - Total records
   - Date range
   - Valid and invalid date counts/percentages
   - Duplicate record count
   - Valid and invalid coordinate counts/percentages
   - Complete and missing time periods
   - Warning status: Complete, Incomplete, or Needs Review

2. **Executive Insight Cards**
   - Total incidents
   - Highest-risk area
   - Most frequent crime type
   - Peak crime hour
   - Historical trend direction
   - Forecast direction
   - Number of detected anomalies
   - Data quality warning

3. **Historical Trend Fix**
   - Missing time periods are displayed as missing/gaps.
   - Missing periods are not automatically treated as true zero crime counts.

4. **Forecasting Upgrade**
   - Chronological train-test split only
   - Actual vs validation forecast
   - Future forecast with confidence interval
   - MAE, RMSE, and sMAPE
   - Baseline comparison using naive last-observed baseline
   - Reliability status based on history length, missing periods, validation error, and baseline performance

5. **Anomaly Detection Upgrade**
   - Rolling Z-score method
   - Rolling IQR method
   - Expected/baseline count
   - Actual count
   - Score and reason for anomaly

6. **Hotspot Logic Upgrade**
   - Map markers use valid coordinates only
   - Area-level risk ranking remains available even if coordinates are incomplete
   - Risk classification: High, Moderate, Low
   - Recommended actions per risk level

7. **Crime Profile Section**
   - Top 10 crime types
   - Crime by hour
   - Crime by area

8. **Report Generation**
   - Filter settings
   - Data quality summary
   - Executive insights
   - Forecast interpretation
   - Anomaly findings
   - Hotspot findings
   - Recommended actions
   - Data limitations

## Project Structure

```text
crimewatch_corrected_hotspot_system/
├── app.py
├── requirements.txt
├── README.md
├── content/
│   └── cleaned_crime_records.csv
├── templates/
│   ├── base.html
│   ├── login.html
│   ├── records.html
│   ├── record_form.html
│   └── dashboard.html
└── static/
    ├── css/
    │   └── style.css
    └── js/
        └── dashboard.js
```

## Installation

```bash
pip install -r requirements.txt
python app.py
```

Then open:

```text
http://127.0.0.1:5000
```

## Local Testing Account

For local testing, the system creates a default user on first run. For defense or deployment, change this immediately in `app.py` or create a new account and remove the default user from `content/users.csv`:

```text
Username: admin
Password: admin123
```

You may create a new account from the login page.

## Required CSV Columns

The upload function accepts common variants of these fields:

| Standard Field | Accepted Variants |
|---|---|
| date_occ | DATE OCC, Date Occurred, date |
| time_occ | TIME OCC, time |
| area_name | AREA NAME, area, city, place, location |
| crime_type | CRM CD DESC, Crm Cd Desc, crime, crime_description |
| lat | LAT, latitude |
| lon | LON, longitude, lng |
| dr_no | DR_NO, record_id, id |

Required for analytics: date, time, area, and crime type. Coordinates are optional but required for map markers.

## Defense Notes

This version is intended for capstone/thesis defense because it makes the analytics more valid and explainable:

- It separates data quality checking from analytics output.
- It avoids interpreting missing periods as true zero.
- It uses chronological validation for forecasting.
- It compares the forecasting model against a baseline.
- It reports MAE, RMSE, and sMAPE.
- It explains anomaly flags using rolling baselines.
- It separates area-level hotspot ranking from coordinate-based map plotting.
- It includes data limitations in the generated report.
