# ML methodology

Run everything with `python -m app.ml.pipeline all` from `backend/` (after
`pip install -r requirements-ml.txt`). Measured results are on the Model Performance page
and in [BUILD_STATUS.md](../BUILD_STATUS.md); this document explains how they are produced.

## Datasets

| Dataset | Used for | Source | Status |
|---|---|---|---|
| NASA C-MAPSS FD001 | RUL regression, failure-within-30-cycles classifier, anomaly detection | NASA Prognostics Center of Excellence | downloaded automatically |
| AI4I 2020 | Component failure category classifier | UCI Machine Learning Repository | downloaded automatically |
| Microsoft Azure Predictive Maintenance | Maintenance and failure history analytics | Kaggle (account required) | not integrated yet |

Each archive's SHA-256 is written to `backend/data/manifest.json`; its first 12 characters
are the **dataset version** logged with every model. Loaders validate column counts,
missing values and that cycles are consecutive within each engine.

## C-MAPSS pipeline

**Labels.** Training engines run to failure, so RUL = last cycle − current cycle. The
target is capped at 125 cycles (piecewise-linear RUL), the usual choice because
degradation is not observable early in an engine's life.

**Split.** Training engines are split 80/20 **by engine**, never by row, so no engine
appears on both sides. The 20% is used for early stopping and model selection. The
official test split is used only for the final reported metrics.

**Preprocessing.** Flat sensors are dropped and the remaining ones standardised. Both the
sensor list and the scaler are fitted on the training engines only.

**Features.**
- Tree models: per sensor, the current value, 10- and 30-cycle rolling means, 30-cycle
  rolling standard deviation and a trend term (short mean − long mean), plus the cycle
  count. All windows look backwards only; a test asserts that changing future rows cannot
  change past features.
- Sequence models: sliding windows of 30 cycles of the standardised sensors.

**Models.**

| Name | Algorithm | Role |
|---|---|---|
| `rul-xgboost` | XGBoost regressor on rolling features | serving (it is the one SHAP explains) |
| `rul-lstm` | 2-layer LSTM, 64 units | benchmark comparison |
| `rul-tcn` | Temporal CNN, 4 dilated causal blocks | benchmark comparison |
| `failure-xgboost` | XGBoost classifier: fails within 30 cycles | serving (failure probability) |
| `anomaly-iforest` | Isolation Forest | serving (anomaly events) |
| `anomaly-autoencoder` | Dense autoencoder, reconstruction error | benchmark comparison |

**Evaluation protocol.**
- RUL: prediction at the **last cycle of each of the 100 test engines** against
  `RUL_FD001.txt`, with the same 125 cap on labels. Metrics: RMSE, MAE and the PHM08
  asymmetric score, which penalises late predictions (overestimated RUL) more than early
  ones.
- Failure classifier: same 100 test engines, positive when true RUL ≤ 30.
- Anomaly detectors: fitted **without labels** on training-engine cycles with more than
  125 cycles of life left. Evaluated on validation engines by how well the score separates
  healthy cycles from cycles within 30 of failure (AUROC), plus recall and false-alarm
  rate at the alert threshold (99th percentile of healthy training scores).

**Caveat on comparing with papers.** Published C-MAPSS numbers vary with the RUL cap,
window length and whether test labels are capped. The protocol above is stated with every
model so the numbers can be read correctly; they should not be compared to a paper that
uses a different protocol.

## AI4I pipeline

One label per row from the failure-mode flags (tool wear, heat dissipation, power,
overstrain). Random failures are unpredictable by construction, so rows with only the
random-failure flag are labelled "no failure". Features are the raw process variables
plus temperature difference, mechanical power and wear × torque. Split: stratified 80/20;
the hold-out is used only for the reported metrics. Because about 97% of rows are "no
failure", accuracy is misleading; macro F1 and per-class recall are the numbers to read.

This classifier is a benchmark result only. It is not applied to the fleet, because no
machine in the demo fleet produces AI4I-style process variables.

## Explainability

`rul-xgboost` is explained with exact TreeSHAP:
- **Global:** mean absolute SHAP value per feature over a sample of validation cycles.
- **Local:** for each scored machine's latest prediction, the eight largest contributions
  and the sum of the rest, relative to the model's base value.

The code uses `shap.TreeExplainer` and falls back to XGBoost's built-in TreeSHAP
(`pred_contribs`, the same algorithm) if the installed `shap` cannot parse the model. The
method actually used is stored with every explanation and shown in the UI.

## Which machines are scored, and why

A model is only valid on data from the distribution it was trained on. So:

- The six **turbofan** machines replay real C-MAPSS **test** engines (telemetry source
  `dataset:cmapss-fd001`), spread from near-failure to healthy. They get RUL, failure
  probability, health score, SHAP explanations and anomaly events. The benchmark's true
  remaining life is stored next to each prediction and shown in the UI. One flight cycle
  is replayed as one hour.
- The other 18 machines carry **simulated** telemetry. The benchmark models never saw
  that distribution, so they are not applied to it. These machines are scored by separate
  models trained on simulator output (next section), live, while the simulation runs.

`health_score` is the predicted RUL as a percentage of the 125-cycle cap.

## Models for simulated equipment

`python -m app.ml.pipeline sim` generates 420 independent single-machine runs with the
same simulator the live system uses: healthy operation, sudden faults, and bearing wear
run to failure. Labels come from the simulator's ground truth (true wear and true
remaining life).

- **Features:** each reading becomes load-compensated residuals (standard deviations from
  the healthy expected value at the current load), so one model serves every equipment
  type. Rolling statistics over 1 and 6 simulated hours give 21 features.
- **Split:** by run, 70/15/15.
- **Models:** XGBoost RUL regressor (capped at 24 simulated hours), XGBoost classifier for
  failure within 6 hours, Isolation Forest fitted on healthy readings.
- **Explanations:** XGBoost's built-in exact TreeSHAP per stored prediction.

These metrics measure how well the models recover the simulator's own degradation
process. They are **not** evidence about real pumps, motors or compressors, and the UI
says so wherever they appear. One reading represents ten simulated minutes.

Threshold rules run alongside the models and need no training: a residual beyond 5
standard deviations for 3 consecutive readings raises an alert.

## Experiment tracking

MLflow (SQLite backend at `backend/mlflow.db`, artifacts in `backend/mlartifacts/`) records
parameters, metrics, the evaluation data and the model for every run, and registers each
model by name. Browse with:

```bash
mlflow ui --backend-store-uri sqlite:///mlflow.db
```

The application's own `model_versions` table mirrors each run (name, version, stage,
metrics, protocol, MLflow run id). Retraining archives the previous version of the same
name.

## Not done yet

- Drift monitoring with Evidently.
- FD002–FD004 (multiple operating conditions and fault modes).
- Hyperparameter search; the current settings are reasonable defaults, not tuned.
- Azure Predictive Maintenance ingestion.
