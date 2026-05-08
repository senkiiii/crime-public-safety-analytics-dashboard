from flask import Flask, render_template, request, redirect, url_for, session, flash, jsonify, send_file
from functools import wraps
from pathlib import Path
from datetime import datetime
import csv
import math

import pandas as pd
import numpy as np
from werkzeug.security import generate_password_hash, check_password_hash

try:
    from statsmodels.tsa.statespace.sarimax import SARIMAX
except Exception:
    SARIMAX = None


# =========================================================
# APP CONFIGURATION
# =========================================================

BASE_DIR = Path(__file__).resolve().parent
CONTENT_DIR = BASE_DIR / "content"
CONTENT_DIR.mkdir(exist_ok=True)

USERS_CSV = CONTENT_DIR / "users.csv"
RECORDS_CSV = CONTENT_DIR / "cleaned_crime_records.csv"
REPORT_CSV = CONTENT_DIR / "generated_report.csv"

app = Flask(__name__)
app.secret_key = "crimewatch_final_filtered_secret_key_change_me"

STANDARD_COLUMNS = [
    "record_id",
    "dr_no",
    "date_occ",
    "time_occ",
    "area_name",
    "crime_type",
    "lat",
    "lon",
    "created_at",
    "updated_at"
]


# =========================================================
# INITIAL FILE SETUP
# =========================================================

def now_string():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_users_file():
    if USERS_CSV.exists():
        return

    with USERS_CSV.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["full_name", "email", "username", "password_hash", "created_at"])
        writer.writeheader()
        writer.writerow({
            "full_name": "Admin User",
            "email": "admin@crimewatch.test",
            "username": "admin",
            "password_hash": generate_password_hash("admin123"),
            "created_at": now_string()
        })


def ensure_records_file():
    if RECORDS_CSV.exists():
        return

    with RECORDS_CSV.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=STANDARD_COLUMNS)
        writer.writeheader()


def initialize_files():
    ensure_users_file()
    ensure_records_file()


# =========================================================
# USER AUTHENTICATION
# =========================================================

def load_users():
    ensure_users_file()
    with USERS_CSV.open("r", newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def save_users(users):
    with USERS_CSV.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["full_name", "email", "username", "password_hash", "created_at"])
        writer.writeheader()
        writer.writerows(users)


def current_user():
    return session.get("user")


@app.context_processor
def inject_user():
    return {"user": current_user()}


def login_required(route_function):
    @wraps(route_function)
    def wrapper(*args, **kwargs):
        if not current_user():
            flash("Please log in first.", "error")
            return redirect(url_for("login"))
        return route_function(*args, **kwargs)
    return wrapper


# =========================================================
# CSV RECORD HELPERS
# =========================================================

def read_records():
    ensure_records_file()
    with RECORDS_CSV.open("r", newline="", encoding="utf-8") as file:
        rows = list(csv.DictReader(file))

    normalized_rows = []
    for row in rows:
        item = {col: row.get(col, "") for col in STANDARD_COLUMNS}
        normalized_rows.append(item)

    return normalized_rows


def write_records(records):
    with RECORDS_CSV.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=STANDARD_COLUMNS)
        writer.writeheader()
        writer.writerows(records)


def next_record_id(records):
    max_id = 0
    for row in records:
        try:
            max_id = max(max_id, int(row.get("record_id", 0)))
        except Exception:
            pass
    return str(max_id + 1)


def normalize_date(value):
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed.strftime("%Y-%m-%d")


def normalize_time(value):
    try:
        cleaned = str(int(float(str(value).strip()))).zfill(4)
        hour = int(cleaned[:2])
        minute = int(cleaned[2:])
        if 0 <= hour <= 23 and 0 <= minute <= 59:
            return cleaned
        return None
    except Exception:
        return None


def safe_float(value):
    try:
        if value is None or str(value).strip() == "":
            return None
        number = float(value)
        if np.isnan(number) or np.isinf(number):
            return None
        return number
    except Exception:
        return None


def is_valid_coordinate(lat, lon):
    lat_num = safe_float(lat)
    lon_num = safe_float(lon)
    if lat_num is None or lon_num is None:
        return False
    if not (-90 <= lat_num <= 90 and -180 <= lon_num <= 180):
        return False
    # Coordinates at 0,0 are usually placeholder values, not real incident locations.
    if lat_num == 0 and lon_num == 0:
        return False
    return True


def detect_column(df, possible_names):
    normalized = {str(col).strip().lower().replace(" ", "_"): col for col in df.columns}

    for name in possible_names:
        key = name.strip().lower().replace(" ", "_")
        if key in normalized:
            return normalized[key]

    return None


def import_cleaned_csv(file_storage):
    df = pd.read_csv(file_storage)

    mapping = {
        "dr_no": detect_column(df, ["dr_no", "DR_NO", "record_id", "id"]),
        "date_occ": detect_column(df, ["date_occ", "DATE OCC", "Date Occurred", "date"]),
        "time_occ": detect_column(df, ["time_occ", "TIME OCC", "time"]),
        "area_name": detect_column(df, ["area_name", "AREA NAME", "area", "location", "city", "place", "place_name"]),
        "crime_type": detect_column(df, ["crime_type", "CRM CD DESC", "Crm Cd Desc", "crime", "crime_description"]),
        "lat": detect_column(df, ["lat", "LAT", "latitude"]),
        "lon": detect_column(df, ["lon", "LON", "longitude", "lng"])
    }

    required = ["date_occ", "time_occ", "area_name", "crime_type"]
    missing = [field for field in required if mapping[field] is None]

    if missing:
        return 0, f"CSV missing required fields: {', '.join(missing)}"

    imported = []
    skipped = 0

    for _, row in df.iterrows():
        date_occ = normalize_date(row[mapping["date_occ"]])
        time_occ = normalize_time(row[mapping["time_occ"]])
        area_name = str(row[mapping["area_name"]]).strip()
        crime_type = str(row[mapping["crime_type"]]).strip()

        if not date_occ or not time_occ or not area_name or area_name.lower() == "nan" or not crime_type or crime_type.lower() == "nan":
            skipped += 1
            continue

        dr_no = ""
        if mapping["dr_no"] is not None:
            dr_no = str(row[mapping["dr_no"]]).strip()
            if dr_no.lower() == "nan":
                dr_no = ""

        lat = ""
        lon = ""

        if mapping["lat"] is not None:
            lat_value = safe_float(row[mapping["lat"]])
            lat = "" if lat_value is None else str(lat_value)

        if mapping["lon"] is not None:
            lon_value = safe_float(row[mapping["lon"]])
            lon = "" if lon_value is None else str(lon_value)

        timestamp = now_string()

        imported.append({
            "record_id": "",
            "dr_no": dr_no,
            "date_occ": date_occ,
            "time_occ": time_occ,
            "area_name": area_name,
            "crime_type": crime_type,
            "lat": lat,
            "lon": lon,
            "created_at": timestamp,
            "updated_at": timestamp
        })

    if not imported:
        return 0, "No valid records were found in the uploaded CSV."

    for index, item in enumerate(imported, start=1):
        item["record_id"] = str(index)

    write_records(imported)
    note = f" {skipped:,} rows were skipped because required date/time/area/crime fields were invalid." if skipped else ""
    return len(imported), None if not note else None


def validate_record_form(form):
    dr_no = form.get("dr_no", "").strip()
    date_occ = normalize_date(form.get("date_occ", "").strip())
    time_occ = normalize_time(form.get("time_occ", "").strip())
    area_name = form.get("area_name", "").strip().title()
    crime_type = form.get("crime_type", "").strip().upper()
    lat = form.get("lat", "").strip()
    lon = form.get("lon", "").strip()

    if not date_occ:
        return None, "Date occurred is required and must be valid."

    if not time_occ:
        return None, "Time occurred must be valid, such as 0930 or 1530."

    if not area_name:
        return None, "Area or city name is required."

    if not crime_type:
        return None, "Crime type is required."

    if lat and safe_float(lat) is None:
        return None, "Latitude must be numeric."

    if lon and safe_float(lon) is None:
        return None, "Longitude must be numeric."

    if (lat and not lon) or (lon and not lat):
        return None, "Both latitude and longitude must be provided for mapping."

    if lat and lon and not is_valid_coordinate(lat, lon):
        return None, "Latitude and longitude must be within valid coordinate ranges and cannot be 0,0."

    return {
        "dr_no": dr_no,
        "date_occ": date_occ,
        "time_occ": time_occ,
        "area_name": area_name,
        "crime_type": crime_type,
        "lat": lat,
        "lon": lon
    }, None


def get_filter_options():
    records = read_records()
    areas = sorted(set(r["area_name"] for r in records if r.get("area_name")))
    crime_types = sorted(set(r["crime_type"] for r in records if r.get("crime_type")))
    return areas, crime_types


def filter_records(records, area="All", crime_type="All", start_date=None, end_date=None, q=None):
    result = records[:]

    if area and area != "All":
        result = [r for r in result if r.get("area_name") == area]

    if crime_type and crime_type != "All":
        result = [r for r in result if r.get("crime_type") == crime_type]

    if start_date:
        result = [r for r in result if r.get("date_occ") and r.get("date_occ") >= start_date]

    if end_date:
        result = [r for r in result if r.get("date_occ") and r.get("date_occ") <= end_date]

    if q:
        q = q.lower()
        result = [
            r for r in result
            if q in " ".join(str(v).lower() for v in r.values())
        ]

    return result


# =========================================================
# ANALYTICS HELPERS
# =========================================================

def records_to_dataframe(records, drop_invalid_dates=True):
    if not records:
        return pd.DataFrame(columns=STANDARD_COLUMNS)

    df = pd.DataFrame(records)
    for col in STANDARD_COLUMNS:
        if col not in df.columns:
            df[col] = ""

    df["date_parsed"] = pd.to_datetime(df["date_occ"], errors="coerce")
    df["hour"] = df["time_occ"].apply(
        lambda x: int(str(x).zfill(4)[:2])
        if str(x).zfill(4)[:2].isdigit() and 0 <= int(str(x).zfill(4)[:2]) <= 23
        else np.nan
    )
    df["lat_num"] = pd.to_numeric(df["lat"], errors="coerce")
    df["lon_num"] = pd.to_numeric(df["lon"], errors="coerce")
    df["valid_coordinate"] = df.apply(lambda r: is_valid_coordinate(r.get("lat"), r.get("lon")), axis=1)

    if drop_invalid_dates:
        df = df.dropna(subset=["date_parsed"]).copy()
        df["date_occ"] = df["date_parsed"]

    return df


def aggregation_settings(aggregation):
    aggregation = (aggregation or "monthly").lower().strip()

    if aggregation == "daily":
        return "D", "Day", "days", 7, 60, "%Y-%m-%d"
    if aggregation == "weekly":
        return "W-MON", "Week", "weeks", 8, 104, "%Y-%m-%d"

    return "MS", "Month", "months", 6, 24, "%Y-%m"


def period_label(aggregation):
    if aggregation == "daily":
        return "Day"
    if aggregation == "weekly":
        return "Week"
    return "Month"


def prepare_time_series(df, aggregation="monthly"):
    """
    Returns two time-series versions:
    1. full_series: full calendar index with NaN for missing/unconfirmed periods.
    2. model_series: imputed only for model continuity and flagged in data quality.

    Missing periods are not treated as true zero in the dashboard.
    """
    frequency, _, _, _, _, date_format = aggregation_settings(aggregation)

    result = {
        "observed_series": pd.Series(dtype=float),
        "full_series": pd.Series(dtype=float),
        "model_series": pd.Series(dtype=float),
        "missing_periods": [],
        "date_format": date_format,
        "frequency": frequency,
        "imputation_used": False
    }

    if df.empty:
        return result

    date_values = pd.to_datetime(df["date_occ"], errors="coerce").dropna()
    if date_values.empty:
        return result

    if aggregation == "daily":
        period_index = date_values.dt.normalize()
    elif aggregation == "weekly":
        period_index = (date_values - pd.to_timedelta(date_values.dt.weekday, unit="D")).dt.normalize()
    else:
        period_index = date_values.dt.to_period("M").dt.to_timestamp()

    observed = (
        pd.Series(1, index=period_index)
        .groupby(level=0)
        .sum()
        .sort_index()
        .rename("crime_count")
        .astype(float)
    )

    if observed.empty:
        return result

    full_index = pd.date_range(start=observed.index.min(), end=observed.index.max(), freq=frequency)
    full_series = observed.reindex(full_index)
    missing_periods = [idx.strftime(date_format) for idx, value in full_series.items() if pd.isna(value)]

    model_series = full_series.copy()
    imputation_used = bool(model_series.isna().sum() > 0)
    if imputation_used:
        model_series = model_series.interpolate(method="time", limit_direction="both").ffill().bfill()

    result.update({
        "observed_series": observed,
        "full_series": full_series,
        "model_series": model_series,
        "missing_periods": missing_periods,
        "imputation_used": imputation_used
    })
    return result


def compute_data_quality(records, aggregation="monthly"):
    frequency, _, _, _, _, date_format = aggregation_settings(aggregation)
    total = len(records)

    if total == 0:
        return {
            "total_records": 0,
            "date_range": "No records",
            "valid_dates": 0,
            "valid_dates_pct": 0,
            "invalid_dates": 0,
            "invalid_dates_pct": 0,
            "duplicate_records": 0,
            "valid_coordinates": 0,
            "valid_coordinates_pct": 0,
            "invalid_coordinates": 0,
            "invalid_coordinates_pct": 0,
            "complete_time_periods": 0,
            "missing_time_periods": 0,
            "missing_period_list": [],
            "warning_status": "Needs Review",
            "warning_message": "No records available for analytics."
        }

    df = records_to_dataframe(records, drop_invalid_dates=False)
    valid_date_mask = df["date_parsed"].notna()
    valid_dates = int(valid_date_mask.sum())
    invalid_dates = int(total - valid_dates)

    valid_coord_mask = df.apply(lambda r: is_valid_coordinate(r.get("lat"), r.get("lon")), axis=1)
    valid_coordinates = int(valid_coord_mask.sum())
    invalid_coordinates = int(total - valid_coordinates)

    dr_numbers = df["dr_no"].fillna("").astype(str).str.strip()
    has_dr = dr_numbers != ""
    duplicate_by_dr = int(dr_numbers[has_dr].duplicated().sum()) if has_dr.any() else 0
    duplicate_by_fields = int(df.duplicated(subset=["date_occ", "time_occ", "area_name", "crime_type", "lat", "lon"]).sum())
    duplicate_records = duplicate_by_dr if duplicate_by_dr > 0 else duplicate_by_fields

    complete_periods = 0
    missing_periods = []
    date_range = "No valid date range"

    valid_df = df[valid_date_mask].copy()
    if not valid_df.empty:
        valid_df["date_occ"] = valid_df["date_parsed"]
        ts_info = prepare_time_series(valid_df, aggregation=aggregation)
        full_series = ts_info["full_series"]
        complete_periods = int(full_series.notna().sum())
        missing_periods = ts_info["missing_periods"]
        date_range = f"{valid_df['date_parsed'].min().strftime('%Y-%m-%d')} to {valid_df['date_parsed'].max().strftime('%Y-%m-%d')}"

    valid_dates_pct = round((valid_dates / total) * 100, 2) if total else 0
    invalid_dates_pct = round((invalid_dates / total) * 100, 2) if total else 0
    valid_coordinates_pct = round((valid_coordinates / total) * 100, 2) if total else 0
    invalid_coordinates_pct = round((invalid_coordinates / total) * 100, 2) if total else 0

    if invalid_dates == 0 and duplicate_records == 0 and len(missing_periods) == 0 and invalid_coordinates == 0:
        status = "Complete"
        message = "The filtered dataset is complete for date, coordinate, duplicate, and period checks."
    elif invalid_dates_pct > 10 or duplicate_records > 0 or len(missing_periods) > 0 or invalid_coordinates_pct > 25:
        status = "Needs Review"
        message = "The filtered dataset has quality limitations that may affect interpretation."
    else:
        status = "Incomplete"
        message = "Some values are incomplete, but the dataset can still support cautious descriptive analytics."

    return {
        "total_records": int(total),
        "date_range": date_range,
        "valid_dates": valid_dates,
        "valid_dates_pct": valid_dates_pct,
        "invalid_dates": invalid_dates,
        "invalid_dates_pct": invalid_dates_pct,
        "duplicate_records": duplicate_records,
        "valid_coordinates": valid_coordinates,
        "valid_coordinates_pct": valid_coordinates_pct,
        "invalid_coordinates": invalid_coordinates,
        "invalid_coordinates_pct": invalid_coordinates_pct,
        "complete_time_periods": int(complete_periods),
        "missing_time_periods": int(len(missing_periods)),
        "missing_period_list": missing_periods[:25],
        "warning_status": status,
        "warning_message": message
    }


def calculate_metrics(actual, predicted):
    actual_arr = np.asarray(actual, dtype=float)
    pred_arr = np.asarray(predicted, dtype=float)
    mask = np.isfinite(actual_arr) & np.isfinite(pred_arr)
    actual_arr = actual_arr[mask]
    pred_arr = pred_arr[mask]

    if len(actual_arr) == 0:
        return None, None, None

    mae = float(np.mean(np.abs(actual_arr - pred_arr)))
    rmse = float(np.sqrt(np.mean((actual_arr - pred_arr) ** 2)))
    denominator = np.abs(actual_arr) + np.abs(pred_arr)
    smape_terms = np.where(denominator == 0, 0, 2 * np.abs(pred_arr - actual_arr) / denominator)
    smape = float(np.mean(smape_terms) * 100)
    return round(mae, 2), round(rmse, 2), round(smape, 2)


def reliability_status(method, smape, baseline_smape, imputation_used, observed_points, required_points):
    if observed_points < 6:
        return "Low - insufficient history"
    if method.startswith("Naive"):
        return "Low - baseline only"
    if smape is None:
        return "Needs Review - validation unavailable"
    if baseline_smape is not None and smape > baseline_smape:
        return "Needs Review - model did not beat baseline"
    if imputation_used:
        return "Moderate - missing periods were imputed for modeling"
    if observed_points >= required_points and smape <= 30:
        return "High - acceptable validation error"
    if smape <= 50:
        return "Moderate - usable with caution"
    return "Low - high validation error"


def compute_forecast(ts_info, aggregation="monthly", future_periods=6):
    frequency, _, unit_name, seasonal_period, required_sarima_points, date_format = aggregation_settings(aggregation)
    model_series = ts_info.get("model_series", pd.Series(dtype=float)).dropna()
    full_series = ts_info.get("full_series", pd.Series(dtype=float))
    observed_points = int(full_series.notna().sum()) if full_series is not None else int(len(model_series))

    result = {
        "method": "Not enough data",
        "aggregation": aggregation,
        "unit": unit_name,
        "mae": None,
        "rmse": None,
        "smape": None,
        "baseline_method": "Naive last-observed baseline",
        "baseline_mae": None,
        "baseline_rmse": None,
        "baseline_smape": None,
        "baseline_comparison": "Not available",
        "reliability_status": "Low - insufficient history",
        "train_period": "Not available",
        "test_period": "Not available",
        "validation_actual": [],
        "validation_pred": [],
        "future_forecast": [],
        "future_ci": [],
        "note": ""
    }

    future_periods = max(1, min(int(future_periods or 1), 60))

    if model_series is None or len(model_series) < 3:
        result["note"] = f"At least 3 {unit_name} of valid records are required for basic forecasting."
        return result

    test_size = max(2, int(math.ceil(len(model_series) * 0.2)))
    if len(model_series) - test_size < 2:
        test_size = 1

    train = model_series.iloc[:-test_size]
    test = model_series.iloc[-test_size:]
    date_offset = pd.tseries.frequencies.to_offset(frequency)

    result["train_period"] = f"{train.index.min().strftime(date_format)} to {train.index.max().strftime(date_format)}" if len(train) else "Not available"
    result["test_period"] = f"{test.index.min().strftime(date_format)} to {test.index.max().strftime(date_format)}" if len(test) else "Not available"

    baseline_value = float(train.iloc[-1]) if len(train) else float(model_series.iloc[-1])
    baseline_validation = pd.Series([baseline_value] * len(test), index=test.index)
    b_mae, b_rmse, b_smape = calculate_metrics(test.values, baseline_validation.values)
    result["baseline_mae"] = b_mae
    result["baseline_rmse"] = b_rmse
    result["baseline_smape"] = b_smape

    use_seasonal = len(train) >= required_sarima_points and seasonal_period > 1
    can_model = SARIMAX is not None and len(train) >= 6

    validation_pred = baseline_validation.copy()
    future_index = pd.date_range(start=model_series.index[-1] + date_offset, periods=future_periods, freq=frequency)
    future_forecast = pd.Series([baseline_value] * future_periods, index=future_index)
    future_ci = pd.DataFrame({
        "lower": np.maximum(0, future_forecast - max(float(model_series.std()), 1.0)),
        "upper": future_forecast + max(float(model_series.std()), 1.0)
    }, index=future_index)

    if can_model:
        try:
            seasonal_order = (1, 1, 1, seasonal_period) if use_seasonal else (0, 0, 0, 0)
            model = SARIMAX(
                train,
                order=(1, 1, 1),
                seasonal_order=seasonal_order,
                enforce_stationarity=False,
                enforce_invertibility=False
            )
            fitted = model.fit(disp=False)
            validation_pred = fitted.get_forecast(steps=len(test)).predicted_mean.clip(lower=0)

            final_model = SARIMAX(
                model_series,
                order=(1, 1, 1),
                seasonal_order=seasonal_order,
                enforce_stationarity=False,
                enforce_invertibility=False
            )
            final_fitted = final_model.fit(disp=False)
            future_obj = final_fitted.get_forecast(steps=future_periods)
            future_forecast = future_obj.predicted_mean.clip(lower=0)
            future_ci_raw = future_obj.conf_int().clip(lower=0)

            if future_ci_raw.shape[1] >= 2:
                future_ci = pd.DataFrame({
                    "lower": future_ci_raw.iloc[:, 0],
                    "upper": future_ci_raw.iloc[:, 1]
                }, index=future_ci_raw.index)

            result["method"] = f"SARIMA(1,1,1)(1,1,1,{seasonal_period})" if use_seasonal else "ARIMA/SARIMAX(1,1,1)"
        except Exception as error:
            result["method"] = "Naive Baseline Forecast"
            result["note"] = f"SARIMA could not run, so the baseline forecast was used. Technical note: {error}"
    else:
        result["method"] = "Naive Baseline Forecast"
        if SARIMAX is None:
            result["note"] = "statsmodels is not installed. Install statsmodels to run ARIMA/SARIMA."
        else:
            result["note"] = f"Limited chronological history. Baseline forecast is shown because at least 6 {unit_name} are recommended for model validation."

    mae, rmse, smape = calculate_metrics(test.values, validation_pred.values)
    result["mae"] = mae
    result["rmse"] = rmse
    result["smape"] = smape

    if smape is not None and b_smape is not None:
        if smape < b_smape:
            result["baseline_comparison"] = f"Model improved over baseline by {round(b_smape - smape, 2)} sMAPE points."
        elif smape == b_smape:
            result["baseline_comparison"] = "Model performed the same as the baseline."
        else:
            result["baseline_comparison"] = f"Baseline performed better by {round(smape - b_smape, 2)} sMAPE points. Interpret forecast cautiously."

    result["reliability_status"] = reliability_status(
        result["method"], smape, b_smape, ts_info.get("imputation_used", False), observed_points, required_sarima_points
    )

    result["validation_actual"] = [
        {"period": idx.strftime(date_format), "count": round(float(value), 2)}
        for idx, value in test.items()
    ]
    result["validation_pred"] = [
        {"period": idx.strftime(date_format), "count": round(float(value), 2)}
        for idx, value in validation_pred.items()
    ]
    result["future_forecast"] = [
        {"period": idx.strftime(date_format), "count": round(float(value), 2)}
        for idx, value in future_forecast.items()
    ]
    result["future_ci"] = [
        {
            "period": idx.strftime(date_format),
            "lower": round(float(row["lower"]), 2),
            "upper": round(float(row["upper"]), 2)
        }
        for idx, row in future_ci.iterrows()
    ]

    if ts_info.get("imputation_used") and not result["note"]:
        result["note"] = "Missing time periods were not treated as true zero; they were imputed only to keep the forecasting model chronological."

    return result


def detect_anomalies(ts_info, aggregation="monthly", method="rolling_zscore", threshold=2.0):
    full_series = ts_info.get("full_series", pd.Series(dtype=float))
    model_series = ts_info.get("model_series", pd.Series(dtype=float))
    _, _, _, default_window, _, date_format = aggregation_settings(aggregation)

    if full_series is None or len(full_series.dropna()) < 3:
        return []

    method = (method or "rolling_zscore").lower().strip()
    if method == "zscore":
        method = "rolling_zscore"

    window = max(3, min(default_window, max(3, len(model_series) // 2)))
    anomaly_rows = []

    working = pd.DataFrame({"actual": full_series, "model_value": model_series})

    if method == "iqr":
        rolling_q1 = working["model_value"].rolling(window=window, min_periods=3).quantile(0.25).shift(1)
        rolling_q3 = working["model_value"].rolling(window=window, min_periods=3).quantile(0.75).shift(1)
        rolling_iqr = rolling_q3 - rolling_q1
        lower = (rolling_q1 - 1.5 * rolling_iqr).clip(lower=0)
        upper = rolling_q3 + 1.5 * rolling_iqr
        expected = ((lower + upper) / 2).fillna(working["model_value"].expanding().mean().shift(1))
        score = working["actual"] - expected
        status = (working["actual"] < lower) | (working["actual"] > upper)
        method_label = f"Rolling IQR, window={window}"
    else:
        rolling_mean = working["model_value"].rolling(window=window, min_periods=3).mean().shift(1)
        rolling_std = working["model_value"].rolling(window=window, min_periods=3).std(ddof=0).shift(1)
        expected = rolling_mean.fillna(working["model_value"].expanding().mean().shift(1))
        safe_std = rolling_std.replace(0, np.nan)
        score = (working["actual"] - expected) / safe_std
        status = score.abs() >= float(threshold)
        method_label = f"Rolling Z-score, window={window}"

    for idx, row in working.iterrows():
        actual = row["actual"]
        if pd.isna(actual):
            continue

        expected_value = expected.loc[idx] if idx in expected.index else np.nan
        score_value = score.loc[idx] if idx in score.index else np.nan
        is_anomaly = bool(status.loc[idx]) if idx in status.index and not pd.isna(status.loc[idx]) else False

        if pd.isna(expected_value):
            reason = "Not enough previous periods to compute a rolling baseline."
            expected_out = None
            score_out = None
            is_anomaly = False
        else:
            expected_out = round(float(expected_value), 2)
            score_out = round(float(score_value), 2) if not pd.isna(score_value) and np.isfinite(score_value) else None
            if is_anomaly:
                direction = "higher" if actual > expected_value else "lower"
                reason = f"Actual count is {direction} than the rolling expected baseline."
            else:
                reason = "Within the rolling expected range."

        anomaly_rows.append({
            "timestamp": idx.strftime(date_format),
            "actual_count": int(round(float(actual))),
            "expected_count": expected_out,
            "score": score_out,
            "status": "Anomaly" if is_anomaly else "Normal",
            "method": method_label,
            "threshold": float(threshold),
            "reason": reason
        })

    return anomaly_rows


def risk_recommendation(risk_level):
    if risk_level == "High":
        return "Prioritize patrol visibility, barangay coordination, and incident-specific prevention activities."
    if risk_level == "Moderate":
        return "Monitor the area regularly and review crime-type patterns for targeted prevention."
    return "Maintain routine monitoring and continue community reporting mechanisms."


def compute_hotspots(df):
    if df.empty:
        return []

    grouped = (
        df.groupby("area_name")
        .size()
        .reset_index(name="incident_count")
        .sort_values("incident_count", ascending=False)
    )

    if grouped.empty:
        return []

    high_cut = grouped["incident_count"].quantile(0.75)
    moderate_cut = grouped["incident_count"].quantile(0.50)

    valid_points = df[df["valid_coordinate"]].copy()
    centroid_map = {}
    if not valid_points.empty:
        centroids = valid_points.groupby("area_name")[["lat_num", "lon_num"]].median().reset_index()
        centroid_map = {
            row["area_name"]: (float(row["lat_num"]), float(row["lon_num"]))
            for _, row in centroids.iterrows()
        }

    hotspots = []
    for rank, (_, row) in enumerate(grouped.iterrows(), start=1):
        count = int(row["incident_count"])
        if count >= high_cut:
            risk = "High"
        elif count >= moderate_cut:
            risk = "Moderate"
        else:
            risk = "Low"

        lat_lon = centroid_map.get(row["area_name"])
        hotspots.append({
            "rank": rank,
            "area_name": row["area_name"],
            "incident_count": count,
            "risk_level": risk,
            "lat": lat_lon[0] if lat_lon else None,
            "lon": lat_lon[1] if lat_lon else None,
            "mapped": bool(lat_lon),
            "recommendation": risk_recommendation(risk)
        })

    return hotspots


def compute_trend(series):
    observed = series.dropna() if series is not None else pd.Series(dtype=float)
    if len(observed) < 2:
        return {
            "trend_direction": "Not enough data",
            "trend_percentage": None,
            "first_count": None,
            "last_count": None,
            "interpretation": "At least two observed periods are required to compute trend change."
        }

    first = float(observed.iloc[0])
    last = float(observed.iloc[-1])
    if first == 0:
        pct = None
    else:
        pct = round(((last - first) / first) * 100, 2)

    if pct is None:
        direction = "Change cannot be computed"
    elif pct > 5:
        direction = "Increasing"
    elif pct < -5:
        direction = "Decreasing"
    else:
        direction = "Stable"

    return {
        "trend_direction": direction,
        "trend_percentage": pct,
        "first_count": int(round(first)),
        "last_count": int(round(last)),
        "interpretation": "Trend is based only on observed periods. Missing periods are not counted as true zero."
    }


def build_executive_insights(df, quality, forecast, anomalies, hotspots, trend):
    total_incidents = int(len(df))
    highest_area = hotspots[0]["area_name"] if hotspots else "Not available"
    highest_area_count = hotspots[0]["incident_count"] if hotspots else 0

    crime_counts = df.groupby("crime_type").size().sort_values(ascending=False) if not df.empty else pd.Series(dtype=int)
    top_crime = crime_counts.index[0] if len(crime_counts) else "Not available"
    top_crime_count = int(crime_counts.iloc[0]) if len(crime_counts) else 0

    hour_counts = df.dropna(subset=["hour"]).groupby("hour").size().sort_values(ascending=False) if not df.empty else pd.Series(dtype=int)
    peak_hour = f"{int(hour_counts.index[0]):02d}:00" if len(hour_counts) else "Not available"
    peak_hour_count = int(hour_counts.iloc[0]) if len(hour_counts) else 0

    anomaly_count = sum(1 for item in anomalies if item["status"] == "Anomaly")

    return [
        {
            "title": "Total Incidents",
            "value": f"{total_incidents:,}",
            "statement": "Filtered records included in the current analytics run."
        },
        {
            "title": "Highest-Risk Area",
            "value": highest_area,
            "statement": f"{highest_area_count:,} incidents; use this as a prioritization signal, not as proof of causality."
        },
        {
            "title": "Most Frequent Crime Type",
            "value": top_crime,
            "statement": f"{top_crime_count:,} records under the current filters."
        },
        {
            "title": "Peak Crime Hour",
            "value": peak_hour,
            "statement": f"{peak_hour_count:,} records occurred during this hour band."
        },
        {
            "title": "Historical Trend",
            "value": trend["trend_direction"],
            "statement": f"Trend change: {trend['trend_percentage']}%" if trend["trend_percentage"] is not None else trend["interpretation"]
        },
        {
            "title": "Forecast Direction",
            "value": forecast.get("direction", "Not available"),
            "statement": forecast.get("reliability_status", "Forecast reliability not available.")
        },
        {
            "title": "Detected Anomalies",
            "value": f"{anomaly_count:,}",
            "statement": "Periods flagged by the selected rolling anomaly method."
        },
        {
            "title": "Data Quality Warning",
            "value": quality["warning_status"],
            "statement": quality["warning_message"]
        }
    ]


def forecast_direction(series, future_forecast):
    observed = series.dropna() if series is not None else pd.Series(dtype=float)
    if len(observed) == 0 or not future_forecast:
        return "Not available"

    recent_window = min(3, len(observed))
    recent_avg = float(observed.tail(recent_window).mean())
    forecast_avg = float(np.mean([item["count"] for item in future_forecast]))

    if recent_avg == 0:
        return "Not enough baseline"
    if forecast_avg > recent_avg * 1.10:
        return "Increasing"
    if forecast_avg < recent_avg * 0.90:
        return "Decreasing"
    return "Stable"


def build_analysis(
    area="All",
    crime_type="All",
    start_date=None,
    end_date=None,
    aggregation="monthly",
    anomaly_method="rolling_zscore",
    anomaly_threshold=2.0,
    future_periods=6
):
    records = read_records()
    records = filter_records(records, area=area, crime_type=crime_type, start_date=start_date, end_date=end_date)
    quality = compute_data_quality(records, aggregation=aggregation)
    df = records_to_dataframe(records, drop_invalid_dates=True)

    if df.empty:
        return None

    ts_info = prepare_time_series(df, aggregation=aggregation)
    full_series = ts_info["full_series"]
    forecast = compute_forecast(ts_info, aggregation=aggregation, future_periods=future_periods)
    forecast["direction"] = forecast_direction(full_series, forecast.get("future_forecast", []))
    anomalies = detect_anomalies(ts_info, aggregation=aggregation, method=anomaly_method, threshold=anomaly_threshold)
    hotspots = compute_hotspots(df)
    trend = compute_trend(full_series)

    area_summary = (
        df.groupby("area_name")
        .size()
        .reset_index(name="count")
        .sort_values("count", ascending=False)
        .head(10)
    )

    crime_summary = (
        df.groupby("crime_type")
        .size()
        .reset_index(name="count")
        .sort_values("count", ascending=False)
        .head(10)
    )

    hour_summary = (
        df.dropna(subset=["hour"])
        .groupby("hour")
        .size()
        .reindex(range(24), fill_value=0)
        .reset_index(name="count")
    )

    anomaly_count = sum(1 for item in anomalies if item["status"] == "Anomaly")
    high_risk_count = sum(1 for item in hotspots if item["risk_level"] == "High")
    moderate_risk_count = sum(1 for item in hotspots if item["risk_level"] == "Moderate")
    low_risk_count = sum(1 for item in hotspots if item["risk_level"] == "Low")
    mapped_hotspots = sum(1 for item in hotspots if item["mapped"])

    date_format = ts_info["date_format"]
    period_name = period_label(aggregation)
    executive_insights = build_executive_insights(df, quality, forecast, anomalies, hotspots, trend)

    highest_period_idx = full_series.dropna().idxmax()
    lowest_period_idx = full_series.dropna().idxmin()

    limitations = []
    if quality["invalid_dates"] > 0:
        limitations.append("Some records have missing or invalid dates and were excluded from time-based analytics.")
    if quality["invalid_coordinates"] > 0:
        limitations.append("Some records have missing or invalid coordinates and were excluded from map markers.")
    if quality["missing_time_periods"] > 0:
        limitations.append("Missing time periods were not treated as true zero; interpret trend and forecast cautiously.")
    if forecast["method"].startswith("Naive"):
        limitations.append("Forecasting used a baseline method because the time series is limited or SARIMA was unavailable.")
    if not limitations:
        limitations.append("No major automated data quality limitation was detected for the current filters.")

    recommendation = "Prioritize high-risk areas, monitor anomaly periods, and validate forecast results with operational context before deployment decisions."

    return {
        "filters": {
            "area": area,
            "crime_type": crime_type,
            "start_date": start_date or "All",
            "end_date": end_date or "All",
            "aggregation": aggregation,
            "forecast_horizon": int(future_periods),
            "forecast_unit": forecast["unit"],
            "anomaly_method": anomaly_method,
            "anomaly_threshold": anomaly_threshold
        },
        "data_quality": quality,
        "executive_insights": executive_insights,
        "trend": trend,
        "overview": {
            "total_records": int(len(df)),
            "total_areas": int(df["area_name"].nunique()),
            "total_crime_types": int(df["crime_type"].nunique()),
            "date_min": df["date_occ"].min().strftime("%Y-%m-%d"),
            "date_max": df["date_occ"].max().strftime("%Y-%m-%d"),
            "total_periods": int(full_series.notna().sum()),
            "period_label": period_name,
            "total_anomalies": int(anomaly_count),
            "high_risk_hotspots": int(high_risk_count),
            "moderate_risk_hotspots": int(moderate_risk_count),
            "low_risk_hotspots": int(low_risk_count),
            "mapped_hotspots": int(mapped_hotspots),
            "forecast_risk": forecast.get("direction", "Not available"),
            "mae": forecast["mae"],
            "rmse": forecast["rmse"],
            "smape": forecast["smape"],
            "baseline_smape": forecast["baseline_smape"],
            "forecast_method": forecast["method"],
            "forecast_reliability": forecast["reliability_status"],
            "note": forecast["note"]
        },
        "series": [
            {"period": idx.strftime(date_format), "count": None if pd.isna(value) else int(round(float(value))), "missing": bool(pd.isna(value))}
            for idx, value in full_series.items()
        ],
        "forecast": forecast,
        "anomalies": anomalies,
        "hotspots": hotspots[:25],
        "area_summary": [
            {"area": row["area_name"], "count": int(row["count"])}
            for _, row in area_summary.iterrows()
        ],
        "crime_summary": [
            {"crime_type": row["crime_type"], "count": int(row["count"])}
            for _, row in crime_summary.iterrows()
        ],
        "hour_summary": [
            {"hour": int(row["hour"]), "count": int(row["count"])}
            for _, row in hour_summary.iterrows()
        ],
        "report": {
            "generated_at": now_string(),
            "area": area,
            "crime_type": crime_type,
            "date_coverage": f"{df['date_occ'].min().strftime('%Y-%m-%d')} to {df['date_occ'].max().strftime('%Y-%m-%d')}",
            "aggregation": aggregation,
            "forecast_horizon": f"{future_periods} {forecast['unit']}",
            "anomaly_method": anomaly_method,
            "anomaly_threshold": anomaly_threshold,
            "highest_period": highest_period_idx.strftime(date_format),
            "highest_count": int(round(float(full_series.dropna().max()))),
            "lowest_period": lowest_period_idx.strftime(date_format),
            "lowest_count": int(round(float(full_series.dropna().min()))),
            "total_crimes": int(round(float(full_series.dropna().sum()))),
            "summary_findings": executive_insights,
            "forecast_interpretation": f"Forecast direction is {forecast.get('direction', 'Not available')} with reliability status: {forecast['reliability_status']}.",
            "anomaly_findings": f"{anomaly_count} anomaly period(s) detected using {anomalies[0]['method'] if anomalies else anomaly_method}.",
            "hotspot_findings": f"{high_risk_count} high-risk, {moderate_risk_count} moderate-risk, and {low_risk_count} low-risk area(s) were identified.",
            "recommendation": recommendation,
            "limitations": limitations
        }
    }


def save_generated_report(analysis):
    report = analysis["report"]
    overview = analysis["overview"]
    filters = analysis["filters"]
    quality = analysis["data_quality"]

    rows = [
        {"section": "Filters", "item": "Generated At", "value": report["generated_at"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Filters", "item": "Area/City/Place", "value": filters["area"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Filters", "item": "Crime Type", "value": filters["crime_type"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Filters", "item": "Date Range", "value": f"{filters['start_date']} to {filters['end_date']}", "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Filters", "item": "Aggregation Level", "value": filters["aggregation"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Filters", "item": "Forecast Horizon", "value": f"{filters['forecast_horizon']} {filters['forecast_unit']}", "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Filters", "item": "Anomaly Method", "value": filters["anomaly_method"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Filters", "item": "Anomaly Threshold", "value": filters["anomaly_threshold"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},

        {"section": "Data Quality", "item": "Total Records", "value": quality["total_records"], "timestamp": "", "count": "", "score": "", "status": quality["warning_status"], "recommendation": quality["warning_message"]},
        {"section": "Data Quality", "item": "Date Range", "value": quality["date_range"], "timestamp": "", "count": "", "score": "", "status": quality["warning_status"], "recommendation": ""},
        {"section": "Data Quality", "item": "Valid Dates", "value": f"{quality['valid_dates']} ({quality['valid_dates_pct']}%)", "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Data Quality", "item": "Missing/Invalid Dates", "value": f"{quality['invalid_dates']} ({quality['invalid_dates_pct']}%)", "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Data Quality", "item": "Duplicate Records", "value": quality["duplicate_records"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Data Quality", "item": "Valid Coordinates", "value": f"{quality['valid_coordinates']} ({quality['valid_coordinates_pct']}%)", "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Data Quality", "item": "Missing/Invalid Coordinates", "value": f"{quality['invalid_coordinates']} ({quality['invalid_coordinates_pct']}%)", "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Data Quality", "item": "Complete Time Periods", "value": quality["complete_time_periods"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Data Quality", "item": "Missing Time Periods", "value": quality["missing_time_periods"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": "; ".join(quality["missing_period_list"])},

        {"section": "Summary", "item": "Total Incidents", "value": overview["total_records"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Summary", "item": "Forecast Method", "value": overview["forecast_method"], "timestamp": "", "count": "", "score": "", "status": overview["forecast_reliability"], "recommendation": analysis["forecast"].get("baseline_comparison", "")},
        {"section": "Summary", "item": "MAE/RMSE/sMAPE", "value": f"MAE={overview['mae']}, RMSE={overview['rmse']}, sMAPE={overview['smape']}", "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Summary", "item": "Highest Period", "value": f"{report['highest_period']} ({report['highest_count']})", "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Summary", "item": "Lowest Period", "value": f"{report['lowest_period']} ({report['lowest_count']})", "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
        {"section": "Summary", "item": "Recommendation", "value": report["recommendation"], "timestamp": "", "count": "", "score": "", "status": "", "recommendation": ""},
    ]

    for insight in analysis["executive_insights"]:
        rows.append({
            "section": "Executive Insight",
            "item": insight["title"],
            "value": insight["value"],
            "timestamp": "",
            "count": "",
            "score": "",
            "status": "",
            "recommendation": insight["statement"]
        })

    for item in analysis["hotspots"]:
        rows.append({
            "section": "Hotspots",
            "item": item["area_name"],
            "value": "",
            "timestamp": "",
            "count": item["incident_count"],
            "score": "",
            "status": item["risk_level"],
            "recommendation": item["recommendation"]
        })

    for item in analysis["forecast"]["future_forecast"]:
        rows.append({
            "section": "Forecast",
            "item": "Future Forecast",
            "value": "",
            "timestamp": item["period"],
            "count": item["count"],
            "score": "",
            "status": analysis["forecast"]["reliability_status"],
            "recommendation": analysis["forecast"].get("baseline_comparison", "")
        })

    for item in analysis["anomalies"]:
        if item["status"] == "Anomaly":
            rows.append({
                "section": "Anomalies",
                "item": item["reason"],
                "value": f"Expected={item['expected_count']}",
                "timestamp": item["timestamp"],
                "count": item["actual_count"],
                "score": item["score"],
                "status": item["status"],
                "recommendation": "Validate with incident logs, events, reporting changes, or operational activity."
            })

    for limitation in report["limitations"]:
        rows.append({
            "section": "Data Limitations",
            "item": "Limitation",
            "value": limitation,
            "timestamp": "",
            "count": "",
            "score": "",
            "status": "",
            "recommendation": ""
        })

    with REPORT_CSV.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=["section", "item", "value", "timestamp", "count", "score", "status", "recommendation"])
        writer.writeheader()
        writer.writerows(rows)


# =========================================================
# ROUTES: PAGE 1 LOGIN / SIGN UP
# =========================================================

@app.route("/")
def index():
    if current_user():
        return redirect(url_for("dashboard"))
    return redirect(url_for("login"))


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        action = request.form.get("action")

        if action == "login":
            identifier = request.form.get("identifier", "").strip()
            password = request.form.get("password", "")

            users = load_users()
            matched = None

            for user in users:
                if user["username"] == identifier or user["email"] == identifier:
                    matched = user
                    break

            if matched and check_password_hash(matched["password_hash"], password):
                session["user"] = {
                    "full_name": matched["full_name"],
                    "email": matched["email"],
                    "username": matched["username"]
                }
                return redirect(url_for("dashboard"))

            flash("Invalid username/email or password.", "error")
            return redirect(url_for("login"))

        if action == "signup":
            full_name = request.form.get("full_name", "").strip()
            email = request.form.get("email", "").strip()
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            confirm_password = request.form.get("confirm_password", "")

            if not full_name or not email or not username or not password or not confirm_password:
                flash("Please complete all sign-up fields.", "error")
                return redirect(url_for("login"))

            if not all(ch.isalpha() or ch in " .'-" for ch in full_name):
                flash("Full name must contain letters only.", "error")
                return redirect(url_for("login"))

            if len(username) < 5:
                flash("Username must be at least 5 characters.", "error")
                return redirect(url_for("login"))

            if len(password) < 6:
                flash("Password must be at least 6 characters.", "error")
                return redirect(url_for("login"))

            if password != confirm_password:
                flash("Passwords do not match.", "error")
                return redirect(url_for("login"))

            users = load_users()

            if any(u["username"] == username or u["email"] == email for u in users):
                flash("Email or username already exists.", "error")
                return redirect(url_for("login"))

            users.append({
                "full_name": full_name,
                "email": email,
                "username": username,
                "password_hash": generate_password_hash(password),
                "created_at": now_string()
            })

            save_users(users)
            flash("Account created successfully. You may now log in.", "success")
            return redirect(url_for("login"))

    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


# =========================================================
# ROUTES: PAGE 2 RECORD MANAGEMENT
# =========================================================

@app.route("/records", methods=["GET", "POST"])
@login_required
def records():
    if request.method == "POST":
        file = request.files.get("csv_file")

        if not file or not file.filename.lower().endswith(".csv"):
            flash("Please upload a valid CSV file.", "error")
            return redirect(url_for("records"))

        count, error = import_cleaned_csv(file)

        if error:
            flash(error, "error")
        else:
            flash(f"CSV uploaded successfully. {count:,} cleaned records saved to the system CSV file.", "success")

        return redirect(url_for("records"))

    q = request.args.get("q", "").strip()
    area = request.args.get("area", "All")
    crime_type = request.args.get("crime_type", "All")
    page = max(1, int(request.args.get("page", 1)))
    per_page = 20

    all_records = read_records()
    filtered = filter_records(all_records, area=area, crime_type=crime_type, q=q)

    total_rows = len(filtered)
    total_pages = max(1, math.ceil(total_rows / per_page))
    page = min(page, total_pages)

    start = (page - 1) * per_page
    end = start + per_page

    visible = filtered[start:end]

    areas, crime_types = get_filter_options()

    return render_template(
        "records.html",
        records=visible,
        q=q,
        areas=areas,
        crime_types=crime_types,
        selected_area=area,
        selected_crime_type=crime_type,
        page=page,
        total_pages=total_pages,
        total_rows=total_rows
    )


@app.route("/records/clear", methods=["POST"])
@login_required
def clear_records():
    write_records([])
    flash("All crime records were cleared. Upload a cleaned CSV to begin analysis.", "success")
    return redirect(url_for("records"))


@app.route("/records/add", methods=["GET", "POST"])
@login_required
def add_record():
    if request.method == "POST":
        data, error = validate_record_form(request.form)

        if error:
            flash(error, "error")
            return render_template("record_form.html", mode="add", record=request.form)

        records = read_records()
        timestamp = now_string()

        new_record = {
            "record_id": next_record_id(records),
            "dr_no": data["dr_no"],
            "date_occ": data["date_occ"],
            "time_occ": data["time_occ"],
            "area_name": data["area_name"],
            "crime_type": data["crime_type"],
            "lat": data["lat"],
            "lon": data["lon"],
            "created_at": timestamp,
            "updated_at": timestamp
        }

        records.append(new_record)
        write_records(records)

        flash("Record added and saved to CSV successfully.", "success")
        return redirect(url_for("records"))

    return render_template("record_form.html", mode="add", record={})


@app.route("/records/<record_id>/edit", methods=["GET", "POST"])
@login_required
def edit_record(record_id):
    records = read_records()
    record = next((r for r in records if r.get("record_id") == str(record_id)), None)

    if not record:
        flash("Record not found.", "error")
        return redirect(url_for("records"))

    if request.method == "POST":
        data, error = validate_record_form(request.form)

        if error:
            flash(error, "error")
            return render_template("record_form.html", mode="edit", record=record, record_id=record_id)

        for r in records:
            if r.get("record_id") == str(record_id):
                r["dr_no"] = data["dr_no"]
                r["date_occ"] = data["date_occ"]
                r["time_occ"] = data["time_occ"]
                r["area_name"] = data["area_name"]
                r["crime_type"] = data["crime_type"]
                r["lat"] = data["lat"]
                r["lon"] = data["lon"]
                r["updated_at"] = now_string()
                break

        write_records(records)
        flash("Record updated and saved to CSV successfully.", "success")
        return redirect(url_for("records"))

    return render_template("record_form.html", mode="edit", record=record, record_id=record_id)


@app.route("/records/<record_id>/delete", methods=["POST"])
@login_required
def delete_record(record_id):
    records = read_records()
    before = len(records)
    records = [r for r in records if r.get("record_id") != str(record_id)]

    if len(records) == before:
        flash("Record not found.", "error")
    else:
        write_records(records)
        flash("Record deleted and CSV updated successfully.", "success")

    return redirect(url_for("records"))


@app.route("/download/records")
@login_required
def download_records():
    return send_file(RECORDS_CSV, as_attachment=True, download_name="cleaned_crime_records_updated.csv")


# =========================================================
# ROUTES: PAGE 3 ANALYTICS DASHBOARD
# =========================================================

@app.route("/dashboard")
@login_required
def dashboard():
    areas, crime_types = get_filter_options()
    return render_template("dashboard.html", areas=areas, crime_types=crime_types)


@app.route("/api/dashboard-data")
@login_required
def api_dashboard_data():
    area = request.args.get("area", "All")
    crime_type = request.args.get("crime_type", "All")
    start_date = request.args.get("start_date") or None
    end_date = request.args.get("end_date") or None
    aggregation = request.args.get("aggregation", "monthly")
    anomaly_method = request.args.get("anomaly_method", "rolling_zscore")
    anomaly_threshold = float(request.args.get("anomaly_threshold", 2.0))
    future_periods = int(request.args.get("future_periods", 6))

    analysis = build_analysis(
        area=area,
        crime_type=crime_type,
        start_date=start_date,
        end_date=end_date,
        aggregation=aggregation,
        anomaly_method=anomaly_method,
        anomaly_threshold=anomaly_threshold,
        future_periods=future_periods
    )

    if not analysis:
        return jsonify({
            "success": False,
            "error": "No valid records found. Upload a cleaned CSV or add records first."
        }), 400

    analysis["success"] = True
    analysis["server_time"] = now_string()
    return jsonify(analysis)


@app.route("/api/generate-report", methods=["POST"])
@login_required
def api_generate_report():
    data = request.get_json(silent=True) or {}

    analysis = build_analysis(
        area=data.get("area", "All"),
        crime_type=data.get("crime_type", "All"),
        start_date=data.get("start_date") or None,
        end_date=data.get("end_date") or None,
        aggregation=data.get("aggregation", "monthly"),
        anomaly_method=data.get("anomaly_method", "rolling_zscore"),
        anomaly_threshold=float(data.get("anomaly_threshold", 2.0)),
        future_periods=int(data.get("future_periods", 6))
    )

    if not analysis:
        return jsonify({
            "success": False,
            "error": "No valid records found for report generation."
        }), 400

    save_generated_report(analysis)

    return jsonify({
        "success": True,
        "message": "Report generated and saved to content/generated_report.csv.",
        "report": analysis["report"],
        "overview": analysis["overview"],
        "filters": analysis["filters"],
        "data_quality": analysis["data_quality"]
    })


@app.route("/download/report")
@login_required
def download_report():
    if not REPORT_CSV.exists():
        flash("No generated report found. Generate a report first from the dashboard.", "error")
        return redirect(url_for("dashboard"))

    return send_file(REPORT_CSV, as_attachment=True, download_name="crimewatch_generated_report.csv")


# =========================================================
# STARTUP
# =========================================================

initialize_files()

if __name__ == "__main__":
    app.run(debug=False)
