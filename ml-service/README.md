# CyberShield classification service

This Python service hosts two separate models: a TF-IDF + Logistic Regression text classifier for incident reports and a Random Forest classifier for URLs. Both are initial baselines, not production-validated threat detectors. The UCI SMS starter corpus only distinguishes `SPAM` from `OTHER`; it does not train phishing, malware, fraud, espionage, or other incident classes.

## Public starter data

- [UCI SMS Spam Collection](https://archive.ics.uci.edu/dataset/228/sms+spam+collection): public research corpus with `ham` and `spam` SMS labels. The included downloader maps those labels to `OTHER` and `SPAM`; this avoids treating ordinary SMS as proof an incident is legitimate.
- [Apache SpamAssassin Public Corpus](https://spamassassin.apache.org/old/publiccorpus/): public ham/spam email archives. This is another binary spam source, not a labeled dataset for CyberShield's full incident taxonomy.
- [UCI Phishing Websites](https://archive.ics.uci.edu/dataset/327/phishing+websites): phishing-related labeled data, but its features are tabular URL/site properties rather than incident text, so it cannot be fed directly to this text model.
- [UCI PhiUSIIL Phishing URL (Website)](https://archive.ics.uci.edu/dataset/967/phiusil+phishing+url+dataset): labeled raw URLs, with label `0` for phishing and `1` for legitimate. CyberShield extracts URL-string features from these values; the model does not visit URLs or inspect their page contents. Dataset by Arvind Prasad and Shalini Chandra, DOI [10.1016/j.cose.2023.103545](https://doi.org/10.1016/j.cose.2023.103545), licensed CC BY 4.0.

Do not treat these sources as representative of defence-related incidents. For broader incident classes, prepare a legally usable, reviewed, de-identified text dataset with accurate labels matching the incident types in `train.py`. Never train on private user reports without authorization, de-identification, and an approved data-handling process.
Review each dataset's current terms and attribution requirements before use.

## Setup and train

Requires Python 3.10 or newer.

From this directory, create and activate a virtual environment, then install dependencies:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

Download and normalize the UCI starter corpus, then train:

```powershell
python download_uci_sms.py
python train.py --data data\uci_sms_spam.csv
```

The training CSV must have `text,label` columns. Labels must match the incident classification labels in `train.py`; each label needs at least two examples and the dataset needs at least ten examples. Training prints holdout metrics and saves a local model artifact under `models/`. Review metrics and class coverage before using a model; holdout scores do not establish real-world performance.

To train with reviewed, de-identified project data instead:

```powershell
python train.py --data path\to\reviewed_training.csv
```

## Train the URL classifier

Download and train the separate Random Forest model:

```powershell
python download_uci_url_dataset.py
python train_url_classifier.py --data data\phiusiil_urls.csv
```

The URL training CSV uses `url,label` columns and `PHISHING` / `LEGITIMATE` labels. Training derives the same URL-only features used at prediction time: URL length, special-character count, approximate subdomain count, HTTPS scheme, IP host, suspicious keyword count, and domain characteristics (length, digits, hyphens, dots, and punycode), plus nonstandard-port detection. The subdomain count is a simple hostname-label estimate; it does not use a public-suffix database. Holdout metrics are printed using a stratified split grouped by hostname, reducing same-host leakage between training and evaluation. The model is saved as `models\url_classifier.joblib`.

The service loads `models\url_classifier.pkl` by default. It expects the artifact's ordered `feature_columns` and integer classes `0` (legitimate) and `1` (malicious). The service builds punctuation counts, letter/digit counts, HTTPS/IP flags, a known-shortener flag, and an anomaly flag from the URL indicators. The pickle does not include its feature-generation code, so these rules must match the preprocessing used to train it; use `URL_MODEL_PATH` to select the earlier `url_classifier.joblib` format if desired.

The UCI PhiUSIIL dataset also contains page-derived features, but this model deliberately does not use them: the deployed analyzer receives only the URL string and does not fetch or execute the target. Avoid visiting submitted URLs during analysis.

## Run and integrate

Start the service after training:

```powershell
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

The Node server calls `POST /api/v1/analyze/incident` and `POST /api/v1/analyze/url` at `ML_SERVICE_URL` (defaults to `http://localhost:8000`). The URL endpoint expects `{"url":"https://example.com","requestId":"REQ-..."}` and returns a phishing label, confidence, 0-100 phishing risk score, indicators, and recommendation. The URL model is loaded separately from the incident text model; set `URL_MODEL_PATH` to use another trusted artifact and `URL_MODEL_CONFIDENCE_THRESHOLD` to change its minimum confidence (default `0.6`). URL predictions below the threshold return `UNKNOWN`. A missing model returns `503`; the Node integration reports ML unavailable rather than fabricating a prediction. Restart the service after training or replacing a model.

For incident text, set `MODEL_PATH` to use a different trusted model artifact and `MODEL_CONFIDENCE_THRESHOLD` to change the minimum probability required to return a known label (default `0.55`). Lower-confidence predictions are returned as `UNKNOWN`. URL scores are model-estimated phishing scores and are not calibrated probabilities. All model outputs require human review and must not be used as the sole basis for case or security decisions.

## Container deployment

The Docker image uses the compact `models\url_classifier.joblib` artifact. The
two deployment artifacts must exist before building:

- `models\incident_classifier.joblib`
- `models\url_classifier.joblib`

These are produced by `train.py` and `train_url_classifier.py`, respectively.
They are allowed by `.gitignore` so Git-based deployment can include them. The
legacy `url_classifier.pkl` is not included in the image.

Build and run from this directory:

```powershell
docker build -t cybershield-ml .
docker run --rm -p 8000:8000 -e PORT=8000 cybershield-ml
```

Check `http://localhost:8000/health` for readiness. Configure the Node server's
`ML_SERVICE_URL` with the ML service's reachable base URL. For containers on the
same network, use the ML service's network name (for example,
`http://ml-service:8000`), not `localhost`.

## Render native deployment

Set the Render service's **Root Directory** to `ml-service`. The included
`.python-version` pins native builds to Python 3.12.10, which has compatible
wheels for the dependencies in `requirements.txt`; Python 3.14 may try to
build these packages from source.

Use these Render commands:

- Build: `pip install -r requirements.txt`
- Start: `python -m uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- Health check path: `/health`

If Render still selects another Python version, set the service environment
variable `PYTHON_VERSION` to `3.12.10`.

## Tests

```powershell
python -m unittest discover -s tests -v
```
