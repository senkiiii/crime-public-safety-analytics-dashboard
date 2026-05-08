const plotConfig = {
    responsive: true,
    displaylogo: false,
    displayModeBar: true,
    scrollZoom: true
};

let hotspotMap = null;
let hotspotMarkers = [];

function byId(id) { return document.getElementById(id); }

function escapeHTML(value) {
    return String(value ?? "")
        .replace(/&/g, "&amp;")
        .replace(/</g, "&lt;")
        .replace(/>/g, "&gt;")
        .replace(/"/g, "&quot;")
        .replace(/'/g, "&#039;");
}

function formatNumber(value) {
    if (value === null || value === undefined || value === "" || Number.isNaN(Number(value))) return "-";
    if (value === "-") return "-";
    return Number(value).toLocaleString();
}

function formatPercent(value) {
    if (value === null || value === undefined || value === "") return "-";
    return `${Number(value).toLocaleString()}%`;
}

function setText(id, value) {
    const element = byId(id);
    if (element) element.textContent = value ?? "-";
}

function showBox(id, message) {
    const box = byId(id);
    if (!box) return;
    if (!message) {
        box.classList.add("hidden");
        box.textContent = "";
    } else {
        box.classList.remove("hidden");
        box.textContent = message;
    }
}

function getParams() {
    return new URLSearchParams({
        area: byId("area").value,
        crime_type: byId("crimeType").value,
        start_date: byId("startDate").value,
        end_date: byId("endDate").value,
        aggregation: byId("aggregation").value,
        future_periods: byId("futurePeriods").value,
        anomaly_method: byId("anomalyMethod").value,
        anomaly_threshold: byId("anomalyThreshold").value
    });
}

function getPayload() {
    return {
        area: byId("area").value,
        crime_type: byId("crimeType").value,
        start_date: byId("startDate").value,
        end_date: byId("endDate").value,
        aggregation: byId("aggregation").value,
        future_periods: byId("futurePeriods").value,
        anomaly_method: byId("anomalyMethod").value,
        anomaly_threshold: byId("anomalyThreshold").value
    };
}

function updateFilterSummary(data) {
    const f = data.filters;
    setText("filterArea", f.area);
    setText("filterCrime", f.crime_type);
    setText("filterDateRange", `${f.start_date} to ${f.end_date}`);
    setText("filterAggregation", f.aggregation);
    setText("filterHorizon", `${f.forecast_horizon} ${f.forecast_unit}`);
    setText("filterAnomaly", `${f.anomaly_method}, threshold ${f.anomaly_threshold}`);
}

function qualityClass(status) {
    if (status === "Complete") return "success";
    if (status === "Incomplete") return "warning";
    return "danger";
}

function updateDataQuality(data) {
    const q = data.data_quality || {};
    const badge = byId("qualityStatus");
    if (badge) {
        badge.className = `badge ${qualityClass(q.warning_status)}`;
        badge.textContent = q.warning_status || "Needs Review";
    }
    setText("dqTotalRecords", formatNumber(q.total_records));
    setText("dqDateRange", q.date_range || "-");
    setText("dqValidDates", `${formatNumber(q.valid_dates)} (${formatPercent(q.valid_dates_pct)})`);
    setText("dqInvalidDates", `${formatNumber(q.invalid_dates)} (${formatPercent(q.invalid_dates_pct)})`);
    setText("dqDuplicates", formatNumber(q.duplicate_records));
    setText("dqValidCoords", `${formatNumber(q.valid_coordinates)} (${formatPercent(q.valid_coordinates_pct)})`);
    setText("dqInvalidCoords", `${formatNumber(q.invalid_coordinates)} (${formatPercent(q.invalid_coordinates_pct)})`);
    setText("dqCompletePeriods", formatNumber(q.complete_time_periods));
    setText("dqMissingPeriods", formatNumber(q.missing_time_periods));
    setText("dqWarningMessage", q.warning_message || "-");
}

function updateInsightCards(data) {
    const box = byId("insightCards");
    const insights = data.executive_insights || [];
    if (!box) return;
    if (!insights.length) {
        box.innerHTML = `<div class="insight-card"><span>No insight</span><strong>-</strong><p>No insight available.</p></div>`;
        return;
    }
    box.innerHTML = insights.map(item => `
        <div class="insight-card">
            <span>${escapeHTML(item.title)}</span>
            <strong>${escapeHTML(item.value)}</strong>
            <p>${escapeHTML(item.statement)}</p>
        </div>
    `).join("");
}

function updateKPIs(data) {
    const o = data.overview;
    setText("totalRecords", formatNumber(o.total_records));
    setText("totalPeriods", formatNumber(o.total_periods));
    setText("totalAreas", formatNumber(o.total_areas));
    setText("totalCrimeTypes", formatNumber(o.total_crime_types));
    setText("totalAnomalies", formatNumber(o.total_anomalies));
    setText("mappedHotspots", formatNumber(o.mapped_hotspots));
    setText("highRiskHotspots", formatNumber(o.high_risk_hotspots));
    setText("moderateRiskHotspots", formatNumber(o.moderate_risk_hotspots));
    setText("lowRiskHotspots", formatNumber(o.low_risk_hotspots));
    setText("forecastRisk", o.forecast_risk || "-");
    setText("forecastMethod", o.forecast_method || "-");
    setText("mae", o.mae ?? "-");
    setText("rmse", o.rmse ?? "-");
    setText("smape", o.smape ?? "-");
    setText("lastRun", data.server_time || new Date().toLocaleString());

    const q = data.data_quality || {};
    let note = o.note ? `System Note: ${o.note}` : "";
    if (q.warning_status && q.warning_status !== "Complete") {
        note = `${note ? note + " | " : ""}Data Quality: ${q.warning_message}`;
    }
    showBox("noteBox", note);

    if (o.mapped_hotspots === 0) {
        showBox("mapNoteBox", "No valid latitude/longitude values were found. The hotspot table still works, but map markers require valid lat and lon columns.");
    } else {
        showBox("mapNoteBox", "");
    }

    updateFilterSummary(data);
    updateDataQuality(data);
    updateInsightCards(data);
}

function riskClass(risk) {
    if (risk === "High") return "danger";
    if (risk === "Moderate") return "warning";
    return "success";
}

function riskColor(risk) {
    if (risk === "High") return "#DC2626";
    if (risk === "Moderate") return "#D9A21B";
    return "#0B6B2E";
}

function renderHotspotMap(data) {
    const mapBox = byId("hotspotMap");
    if (!mapBox || typeof L === "undefined") return;

    const hotspots = (data.hotspots || []).filter(item => item.lat !== null && item.lon !== null);

    if (!hotspotMap) {
        hotspotMap = L.map("hotspotMap").setView([14.5995, 120.9842], 6);
        L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
            maxZoom: 18,
            attribution: "&copy; OpenStreetMap contributors"
        }).addTo(hotspotMap);
    }

    hotspotMarkers.forEach(marker => marker.remove());
    hotspotMarkers = [];

    if (!hotspots.length) {
        setTimeout(() => hotspotMap.invalidateSize(), 300);
        return;
    }

    const bounds = [];
    hotspots.forEach(item => {
        const color = riskColor(item.risk_level);
        const marker = L.circleMarker([item.lat, item.lon], {
            radius: item.risk_level === "High" ? 14 : item.risk_level === "Moderate" ? 11 : 8,
            color: color,
            fillColor: color,
            fillOpacity: 0.75,
            weight: 2
        })
        .bindPopup(`
            <strong>${escapeHTML(item.area_name)}</strong><br>
            Incidents: ${formatNumber(item.incident_count)}<br>
            Risk: ${escapeHTML(item.risk_level)}<br>
            Coordinates: ${Number(item.lat).toFixed(4)}, ${Number(item.lon).toFixed(4)}<br><br>
            <strong>Recommended Action:</strong><br>
            ${escapeHTML(item.recommendation)}
        `)
        .addTo(hotspotMap);
        hotspotMarkers.push(marker);
        bounds.push([item.lat, item.lon]);
    });

    if (bounds.length) hotspotMap.fitBounds(bounds, { padding: [30, 30] });
    setTimeout(() => hotspotMap.invalidateSize(), 300);
}

function renderHotspotTable(data) {
    const body = byId("hotspotRows");
    const rows = data.hotspots || [];
    if (!body) return;
    if (!rows.length) {
        body.innerHTML = `<tr><td colspan="6">No hotspot results available.</td></tr>`;
        return;
    }
    body.innerHTML = rows.map(row => `
        <tr>
            <td>${formatNumber(row.rank)}</td>
            <td>${escapeHTML(row.area_name)}</td>
            <td>${formatNumber(row.incident_count)}</td>
            <td><span class="badge ${riskClass(row.risk_level)}">${escapeHTML(row.risk_level)}</span></td>
            <td>${row.mapped ? "Yes" : "No valid coordinate"}</td>
            <td>${escapeHTML(row.recommendation)}</td>
        </tr>
    `).join("");
}

function renderTrendChart(data) {
    const series = data.series || [];
    const anomalies = (data.anomalies || []).filter(item => item.status === "Anomaly");

    const trace = {
        x: series.map(item => item.period),
        y: series.map(item => item.missing ? null : item.count),
        mode: "lines+markers",
        name: "Observed Crime Count",
        connectgaps: false,
        line: { width: 3 }
    };

    const traces = [trace];
    const missing = series.filter(item => item.missing);

    if (missing.length) {
        traces.push({
            x: missing.map(item => item.period),
            y: missing.map(() => 0),
            mode: "markers",
            name: "Missing period (not zero)",
            marker: { size: 11, symbol: "circle-open" },
            hovertemplate: "%{x}<br>Missing period, not true zero<extra></extra>"
        });
    }

    if (anomalies.length) {
        traces.push({
            x: anomalies.map(item => item.timestamp),
            y: anomalies.map(item => item.actual_count),
            text: anomalies.map(item => `Expected: ${item.expected_count}<br>Score: ${item.score}<br>${escapeHTML(item.reason)}`),
            mode: "markers",
            name: "Detected Anomaly",
            marker: { size: 15, symbol: "diamond" },
            hovertemplate: "%{x}<br>Actual: %{y}<br>%{text}<extra></extra>"
        });
    }

    const layout = {
        margin: { l: 55, r: 25, t: 25, b: 55 },
        xaxis: { title: "Period", rangeslider: { visible: true } },
        yaxis: { title: "Crime Count" },
        hovermode: "x unified",
        legend: { orientation: "h" },
        plot_bgcolor: "#FFFFFF",
        paper_bgcolor: "#FFFFFF"
    };

    Plotly.react("trendChart", traces, layout, plotConfig);

    const trend = data.trend || {};
    const quality = data.data_quality || {};
    const overview = data.overview || {};
    setText("trendDirection", trend.trend_direction || "-");
    setText("trendPercent", trend.trend_percentage !== null && trend.trend_percentage !== undefined ? `${trend.trend_percentage}%` : "-");
    setText("totalAnomalies", formatNumber(overview.total_anomalies));
    setText("trendWarning", quality.missing_time_periods > 0 ? `${quality.missing_time_periods} missing period(s); not treated as zero` : "No missing period detected");
}

function renderForecastChart(data) {
    const forecast = data.forecast || {};
    const actual = forecast.validation_actual || [];
    const validation = forecast.validation_pred || [];
    const traces = [];

    if (actual.length > 0) {
        traces.push({
            x: actual.map(item => item.period),
            y: actual.map(item => item.count),
            mode: "lines+markers",
            name: "Actual Test Values",
            line: { width: 3 }
        });
    }
    if (validation.length > 0) {
        traces.push({
            x: validation.map(item => item.period),
            y: validation.map(item => item.count),
            mode: "lines+markers",
            name: "Model Validation Forecast",
            line: { dash: "dot", width: 3 }
        });
    }
    if (forecast.future_ci && forecast.future_ci.length > 0) {
        const x = forecast.future_ci.map(item => item.period);
        const upper = forecast.future_ci.map(item => item.upper);
        const lower = forecast.future_ci.map(item => item.lower);
        traces.push({
            x: x.concat([...x].reverse()),
            y: upper.concat([...lower].reverse()),
            fill: "toself",
            name: "Forecast Confidence Interval",
            mode: "lines",
            line: { width: 0 },
            opacity: 0.2,
            hoverinfo: "skip"
        });
    }
    if (forecast.future_forecast && forecast.future_forecast.length > 0) {
        traces.push({
            x: forecast.future_forecast.map(item => item.period),
            y: forecast.future_forecast.map(item => item.count),
            mode: "lines+markers",
            name: "Future Forecast",
            line: { dash: "dash", width: 3 }
        });
    }

    const layout = {
        margin: { l: 55, r: 25, t: 25, b: 55 },
        xaxis: { title: "Period" },
        yaxis: { title: "Crime Count" },
        hovermode: "x unified",
        legend: { orientation: "h" },
        plot_bgcolor: "#FFFFFF",
        paper_bgcolor: "#FFFFFF"
    };
    Plotly.react("forecastChart", traces, layout, plotConfig);

    setText("trainPeriod", forecast.train_period || "-");
    setText("testPeriod", forecast.test_period || "-");
    setText("baselineComparison", forecast.baseline_comparison || "-");
    setText("forecastReliability", forecast.reliability_status || "-");
}

function renderAnomalyChart(data) {
    const series = data.series || [];
    const anomalies = (data.anomalies || []).filter(item => item.status === "Anomaly");
    const traces = [{
        x: series.map(item => item.period),
        y: series.map(item => item.missing ? null : item.count),
        mode: "lines+markers",
        connectgaps: false,
        name: "Observed Period Count"
    }];
    if (anomalies.length > 0) {
        traces.push({
            x: anomalies.map(item => item.timestamp),
            y: anomalies.map(item => item.actual_count),
            text: anomalies.map(item => `Expected: ${item.expected_count}<br>Score: ${item.score}<br>${escapeHTML(item.reason)}`),
            mode: "markers",
            name: "Detected Anomaly",
            marker: { size: 14, symbol: "diamond" }
        });
    }
    const layout = {
        margin: { l: 55, r: 25, t: 25, b: 55 },
        xaxis: { title: "Timestamp" },
        yaxis: { title: "Crime Count" },
        hovermode: "x unified",
        legend: { orientation: "h" },
        plot_bgcolor: "#FFFFFF",
        paper_bgcolor: "#FFFFFF"
    };
    Plotly.react("anomalyChart", traces, layout, plotConfig);
}

function renderBarChart(elementId, labels, values, xTitle, yTitle, horizontal = true) {
    const trace = horizontal
        ? { x: values, y: labels, type: "bar", orientation: "h" }
        : { x: labels, y: values, type: "bar" };
    const layout = {
        margin: horizontal ? { l: 150, r: 20, t: 20, b: 45 } : { l: 55, r: 20, t: 20, b: 55 },
        xaxis: { title: horizontal ? yTitle : xTitle },
        yaxis: { title: horizontal ? xTitle : yTitle, automargin: true },
        plot_bgcolor: "#FFFFFF",
        paper_bgcolor: "#FFFFFF"
    };
    Plotly.react(elementId, [trace], layout, plotConfig);
}

function renderTables(data) {
    const body = byId("anomalyRows");
    const rows = data.anomalies || [];
    if (!body) return;
    if (!rows.length) {
        body.innerHTML = `<tr><td colspan="8">No anomaly results available.</td></tr>`;
        return;
    }
    body.innerHTML = [...rows].reverse().map(row => `
        <tr class="${row.status === "Anomaly" ? "highlight-row" : ""}">
            <td>${escapeHTML(row.timestamp)}</td>
            <td>${escapeHTML(row.method)}</td>
            <td>${escapeHTML(row.threshold)}</td>
            <td>${formatNumber(row.actual_count)}</td>
            <td>${formatNumber(row.expected_count)}</td>
            <td>${row.score ?? "-"}</td>
            <td><span class="badge ${row.status === "Anomaly" ? "danger" : "success"}">${escapeHTML(row.status)}</span></td>
            <td>${escapeHTML(row.reason)}</td>
        </tr>
    `).join("");
}

function renderReportPreview(data) {
    const r = data.report || {};
    setText("highestPeriod", `${r.highest_period} (${formatNumber(r.highest_count)})`);
    setText("lowestPeriod", `${r.lowest_period} (${formatNumber(r.lowest_count)})`);
    setText("reportTotalCrimes", formatNumber(r.total_crimes));
    setText("forecastInterpretation", r.forecast_interpretation || "-");
    setText("anomalyFindings", r.anomaly_findings || "-");
    setText("hotspotFindings", r.hotspot_findings || "-");
    setText("recommendation", r.recommendation || "-");
    setText("limitations", (r.limitations || []).join(" | "));
}

function renderProfileTables(data) {
    const crimeBody = byId("crimeTypeRows");
    const hourBody = byId("hourRows");

    if (crimeBody) {
        const rows = (data.crime_summary || []).slice(0, 10);
        crimeBody.innerHTML = rows.length
            ? rows.map((row, index) => `
                <tr>
                    <td>${index + 1}</td>
                    <td>${escapeHTML(row.crime_type)}</td>
                    <td>${formatNumber(row.count)}</td>
                </tr>
            `).join("")
            : `<tr><td colspan="3">No crime type results available.</td></tr>`;
    }

    if (hourBody) {
        const rows = [...(data.hour_summary || [])]
            .sort((a, b) => Number(b.count || 0) - Number(a.count || 0))
            .slice(0, 5);
        hourBody.innerHTML = rows.length
            ? rows.map((row, index) => `
                <tr>
                    <td>${index + 1}</td>
                    <td>${escapeHTML(String(row.hour).padStart(2, "0"))}:00</td>
                    <td>${formatNumber(row.count)}</td>
                </tr>
            `).join("")
            : `<tr><td colspan="3">No hour results available.</td></tr>`;
    }
}

function renderAll(data) {
    updateKPIs(data);
    renderTrendChart(data);
    renderForecastChart(data);
    renderHotspotMap(data);
    renderHotspotTable(data);
    renderProfileTables(data);
    renderTables(data);
    renderReportPreview(data);
}

async function runAnalysis() {
    showBox("errorBox", "");
    showBox("reportStatus", "");
    try {
        const response = await fetch(`/api/dashboard-data?${getParams().toString()}`);
        const data = await response.json();
        if (!response.ok || !data.success) {
            showBox("errorBox", data.error || "Unable to run analysis.");
            return;
        }
        renderAll(data);
    } catch (error) {
        showBox("errorBox", "Dashboard error: " + error);
    }
}

async function generateReport() {
    showBox("errorBox", "");
    showBox("reportStatus", "");
    try {
        const response = await fetch("/api/generate-report", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(getPayload())
        });
        const data = await response.json();
        if (!response.ok || !data.success) {
            showBox("errorBox", data.error || "Unable to generate report.");
            return;
        }
        showBox("reportStatus", data.message);
    } catch (error) {
        showBox("errorBox", "Report error: " + error);
    }
}

function resetFilters() {
    byId("area").value = "All";
    byId("crimeType").value = "All";
    byId("startDate").value = "";
    byId("endDate").value = "";
    byId("aggregation").value = "monthly";
    byId("futurePeriods").value = 6;
    byId("anomalyMethod").value = "rolling_zscore";
    byId("anomalyThreshold").value = "2.0";
    runAnalysis();
}

document.addEventListener("DOMContentLoaded", () => {
    byId("dashboardFilters").addEventListener("submit", (event) => { event.preventDefault(); runAnalysis(); });
    byId("generateReportBtn").addEventListener("click", generateReport);
    byId("resetFiltersBtn").addEventListener("click", resetFilters);
    byId("aggregation").addEventListener("change", () => {
        const aggregation = byId("aggregation").value;
        if (aggregation === "daily") byId("futurePeriods").value = 7;
        if (aggregation === "weekly") byId("futurePeriods").value = 4;
        if (aggregation === "monthly") byId("futurePeriods").value = 6;
    });
    runAnalysis();
});
