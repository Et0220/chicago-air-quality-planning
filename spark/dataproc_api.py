"""Small Dataproc REST client using the same ADC credentials as GCS."""

import re
from uuid import NAMESPACE_URL, uuid5

import google.auth
from google.auth.transport.requests import AuthorizedSession


class BatchNotFound(RuntimeError):
    pass


def request(state, body=None):
    project, region, batch = (state[k] for k in ("project", "region", "batch"))
    if not all(re.fullmatch(r"[a-z0-9-]+", s) for s in (project, region, batch)):
        raise ValueError("Invalid Dataproc resource name")
    url = f"https://dataproc.googleapis.com/v1/projects/{project}/locations/{region}/batches"
    credentials, _ = google.auth.default(
        scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    with AuthorizedSession(credentials) as session:
        if body is None:
            response = session.get(url + "/" + batch, timeout=60)
        else:
            response = session.post(
                url,
                params={
                    "batchId": batch,
                    "requestId": str(uuid5(NAMESPACE_URL, url + "/" + batch)),
                },
                json=body,
                timeout=60,
            )
        if response.status_code == 404:
            raise BatchNotFound("Dataproc batch does not exist")
        if response.status_code == 409 and body is not None:
            existing = request(state)
            wanted = body["pysparkBatch"]
            actual = existing.get("pysparkBatch", {})
            if any(actual.get(k) != v for k, v in wanted.items()):
                raise ValueError("Batch ID already belongs to a different workload")
            return existing
        if not response.ok:
            raise RuntimeError(
                f"Dataproc {response.status_code}: "
                + response.json().get("error", {}).get("message", "Request failed")
            )
        return response.json()


def batch_body(state, uris, image, runtime, ttl_minutes):
    return {
        "pysparkBatch": {
            "mainPythonFileUri": uris["main"],
            "pythonFileUris": [uris["package"]],
            "fileUris": [uris["manifest"]],
            "args": ["--manifest=manifest.json", f"--output={state['output']}"],
        },
        "runtimeConfig": {
            "version": runtime,
            "containerImage": image,
            "properties": {
                "spark.dynamicAllocation.enabled": "false",
                "spark.executor.instances": "2",
                "spark.executor.cores": "4",
                "spark.driver.cores": "4",
                "spark.sql.shuffle.partitions": "8",
                "spark.executorEnv.TZ": "UTC",
                "spark.driverEnv.TZ": "UTC",
            },
        },
        "environmentConfig": {
            "executionConfig": {
                "serviceAccount": (
                    f"aq-spark@{state['project']}.iam.gserviceaccount.com"
                ),
                "subnetworkUri": (
                    f"projects/{state['project']}/regions/{state['region']}"
                    "/subnetworks/aq-spark"
                ),
                "networkTags": ["aq-spark"],
                "stagingBucket": state["scratch"],
                "ttl": f"{ttl_minutes * 60}s",
            }
        },
    }
