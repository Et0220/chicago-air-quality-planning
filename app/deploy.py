"""Build and deploy the private S21 dashboard with Google ADC and Snowflake WIF."""

import argparse
import base64
import gzip
import hashlib
import io
import json
import os
import tarfile
import time
from pathlib import Path

import google.auth
from google.api_core.exceptions import PreconditionFailed
from google.auth.transport.requests import AuthorizedSession, Request
from google.cloud import storage

from warehouse.connection import connect, environment, settings

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "output/app"
SERVICE = "aq-streamlit"
SNOWFLAKE_USER = "AQ_STREAMLIT"
SOURCE_FILES = (
    ".streamlit/config.toml",
    "app/Dockerfile",
    "app/Dockerfile.dockerignore",
    "app/__init__.py",
    "app/ask.py",
    "app/charts.py",
    "app/dashboard.py",
    "app/data.py",
    "app/quality_evidence.json",
    "app/questions.py",
    "app/recommend.py",
    "app/requirements.txt",
    "app/style.css",
    "mcp/server.py",
    "warehouse/connection.py",
    "warehouse/serving_connection.py",
    "warehouse/mcp_tools.py",
    "warehouse/recommendations.py",
    "warehouse/mcp_sql.py",
    "warehouse/sql.py",
    "warehouse/model.py",
)


def source_archive():
    stream = io.BytesIO()
    with gzip.GzipFile(fileobj=stream, mode="wb", mtime=0) as zipped:
        with tarfile.open(fileobj=zipped, mode="w") as archive:
            for name in SOURCE_FILES:
                source = (ROOT / name).read_bytes()
                member = tarfile.TarInfo(name)
                member.size = len(source)
                member.mode = 0o644
                archive.addfile(member, io.BytesIO(source))
    return stream.getvalue()


def record(name, obj):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / f"{name}.json").write_text(json.dumps(obj, indent=2) + "\n")
    print(json.dumps(obj))


def request(session, method, url, **kw):
    response = session.request(method, url, timeout=25, **kw)
    if not response.ok:
        error = response.json().get("error", {})
        raise RuntimeError(
            f"{method} {url}: {response.status_code} {error.get('message')}"
        )
    return response.json()


def identity_token(credentials):
    credentials.refresh(Request())
    token = getattr(credentials, "id_token", None)
    if not token:
        raise RuntimeError(
            "Google ADC needs an operator identity token for private access"
        )
    claims = json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "==="))
    if not claims.get("email_verified") or claims["iss"] not in (
        "https://accounts.google.com",
        "accounts.google.com",
    ):
        raise RuntimeError("Expected a verified Google operator identity")
    return token, claims["email"]


def submit_build(session, creds, project, region, payload, digest):
    bucket = f"{project}-aq-spark-scratch"
    name = f"build-source/s21/{digest}.tar.gz"
    blob = storage.Client(project=project, credentials=creds).bucket(bucket).blob(name)
    blob.metadata = {"source-sha256": digest}
    try:
        blob.upload_from_string(
            payload, content_type="application/gzip", if_generation_match=0
        )
    except PreconditionFailed:
        blob.reload()
        if (blob.metadata or {}).get("source-sha256") != digest:
            raise RuntimeError("Existing Cloud Build input hash differs")
    image = f"{region}-docker.pkg.dev/{project}/air-quality/{SERVICE}:{digest[:16]}"
    build_base = (
        f"https://cloudbuild.googleapis.com/v1/projects/{project}/locations/global"
    )
    operation = request(
        session,
        "POST",
        f"{build_base}/builds",
        json={
            "source": {
                "storageSource": {
                    "bucket": bucket,
                    "object": name,
                    "generation": str(blob.generation),
                }
            },
            "serviceAccount": (
                f"projects/{project}/serviceAccounts/aq-build@{project}.iam.gserviceaccount.com"
            ),
            "steps": [
                {
                    "name": "gcr.io/cloud-builders/docker",
                    "args": ["build", "-f", "app/Dockerfile", "-t", image, "."],
                },
                {
                    "name": "gcr.io/cloud-builders/docker",
                    "args": [
                        "run",
                        "--rm",
                        "--entrypoint",
                        "python",
                        image,
                        "-c",
                        "import sys; import streamlit; from app import dashboard; "
                        "assert sys.version_info[:2] == (3, 15)",
                    ],
                },
            ],
            "images": [image],
            "timeout": "1200s",
            "options": {"logging": "CLOUD_LOGGING_ONLY"},
        },
    )
    return {
        "build_id": operation["metadata"]["build"]["id"],
        "source_sha256": digest,
        "image_tag": image,
        "source_generation": str(blob.generation),
    }


def runtime_identity(session, project):
    base = f"https://iam.googleapis.com/v1/projects/{project}/serviceAccounts"
    email = f"{SERVICE}@{project}.iam.gserviceaccount.com"
    response = session.get(f"{base}/{email}", timeout=20)
    if response.status_code == 404:
        account = request(
            session,
            "POST",
            base,
            json={
                "accountId": SERVICE,
                "serviceAccount": {"displayName": "Chicago Air Planner"},
            },
        )
    else:
        response.raise_for_status()
        account = response.json()
    return account["email"], str(int(account["uniqueId"]))


def snowflake_identity(subject):
    with connect(settings(), bootstrap=True) as conn, conn.cursor() as cur:
        cur.execute(f"""CREATE USER IF NOT EXISTS {SNOWFLAKE_USER}
            WORKLOAD_IDENTITY = (TYPE = GCP SUBJECT = '{subject}')
            TYPE = SERVICE DEFAULT_ROLE = APP_READER DEFAULT_WAREHOUSE = AQ_XS
            COMMENT = 'Private S21 Cloud Run application identity'""")
        cur.execute(f"GRANT ROLE APP_READER TO USER {SNOWFLAKE_USER}")
        cur.execute(f"SHOW GRANTS TO USER {SNOWFLAKE_USER}")
        fields = [r[0].lower() for r in cur.description]
        grants = [dict(zip(fields, r, strict=True)) for r in cur.fetchall()]
        allowed = {r["role"] for r in grants}
        if allowed != {"APP_READER"}:
            raise RuntimeError("S21 Snowflake identity must have only APP_READER")


def deploy(session, creds, project, region, build, digest):
    if build["source_sha256"] != digest:
        raise RuntimeError("App source has changed. Build the current source first.")
    build_url = (
        f"https://cloudbuild.googleapis.com/v1/projects/{project}/locations/global"
    )
    status_url = f"{build_url}/builds/{build['build_id']}"
    deadline = time.monotonic() + 1200
    status = request(session, "GET", status_url)
    while status["status"] in ("PENDING", "QUEUED", "WORKING"):
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Cloud Build still active: {build['build_id']}")
        time.sleep(8)
        status = request(session, "GET", status_url)
    if status["status"] != "SUCCESS":
        raise RuntimeError(f"Cloud Build status: {status['status']}")
    image_digest = status["results"]["images"][0]["digest"]
    image = build["image_tag"].rsplit(":", 1)[0] + "@" + image_digest
    account = os.environ["AIR_QUALITY_SNOWFLAKE_ACCOUNT"]
    _, operator = identity_token(creds)
    sa, subject = runtime_identity(session, project)
    snowflake_identity(subject)

    base = f"https://run.googleapis.com/v2/projects/{project}/locations/{region}"
    url = f"{base}/services/{SERVICE}"
    spec = {
        "ingress": "INGRESS_TRAFFIC_ALL",
        "invokerIamDisabled": False,
        "template": {
            "serviceAccount": sa,
            "timeout": "3600s",
            "sessionAffinity": True,
            "maxInstanceRequestConcurrency": 8,
            "scaling": {"maxInstanceCount": 2},
            "containers": [
                {
                    "image": image,
                    "ports": [{"containerPort": 8080}],
                    "resources": {
                        "limits": {"cpu": "1", "memory": "1Gi"},
                        "startupCpuBoost": True,
                    },
                    "env": [
                        {"name": "AIR_QUALITY_APP_AUTH", "value": "gcp"},
                        {
                            "name": "AIR_QUALITY_APP_SNOWFLAKE_USER",
                            "value": SNOWFLAKE_USER,
                        },
                        {"name": "AIR_QUALITY_SNOWFLAKE_ACCOUNT", "value": account},
                    ],
                }
            ],
        },
    }
    current = session.get(url, timeout=20)
    if current.status_code == 404:
        operation = request(
            session,
            "POST",
            f"{base}/services",
            params={"serviceId": SERVICE},
            json=spec,
        )
    else:
        current.raise_for_status()
        operation = request(
            session,
            "PATCH",
            url,
            json=spec,
            params={"updateMask": "ingress,invokerIamDisabled,template"},
        )
    op_url = f"https://run.googleapis.com/v2/{operation['name']}"
    deadline = time.monotonic() + 240
    while not operation.get("done"):
        if time.monotonic() >= deadline:
            raise RuntimeError(
                f"Cloud Run deployment still active: {operation['name']}"
            )
        time.sleep(3)
        operation = request(session, "GET", op_url)
    if "error" in operation:
        raise RuntimeError(operation["error"]["message"])
    deployed = request(session, "GET", url)
    policy = request(session, "GET", f"{url}:getIamPolicy")
    bindings = policy.setdefault("bindings", [])
    if any(
        m in ("allUsers", "allAuthenticatedUsers")
        for binding in bindings
        for m in binding["members"]
    ):
        raise RuntimeError("Service permissions include a public binding")
    member = f"user:{operator}"
    invoker = next(
        (
            b
            for b in bindings
            if b["role"] == "roles/run.invoker" and "condition" not in b
        ),
        None,
    )
    if invoker is None:
        bindings.append({"role": "roles/run.invoker", "members": [member]})
    elif member not in invoker["members"]:
        invoker["members"].append(member)
    request(session, "POST", f"{url}:setIamPolicy", json={"policy": policy})
    return {
        "status": "deployed",
        "uri": deployed["uri"],
        "private": True,
        "revision": deployed["latestReadyRevision"].split("/")[-1],
        "image": image,
        "build_id": build["build_id"],
        "source_sha256": digest,
        "database_role": "APP_READER",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("build", "deploy"))
    args = parser.parse_args()
    environment()
    project = settings()["project"]
    region = os.getenv("AIR_QUALITY_GCP_REGION", "us-central1")
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    payload = source_archive()
    digest = hashlib.sha256(payload).hexdigest()
    with AuthorizedSession(credentials) as session:
        if args.action == "build":
            record(
                "build",
                submit_build(session, credentials, project, region, payload, digest),
            )
        else:
            build = json.loads((OUTPUT / "build.json").read_text())
            record(
                "deployment",
                deploy(session, credentials, project, region, build, digest),
            )


if __name__ == "__main__":
    main()
