variable "live_sync_image" {
  type    = string
  default = null
  validation {
    condition     = var.live_sync_image == null ? true : can(regex("@sha256:[a-f0-9]{64}$", var.live_sync_image))
    error_message = "Pin the hourly controller image by digest."
  }
}

variable "live_sync_enabled" {
  type    = bool
  default = false
  validation {
    condition     = !var.live_sync_enabled || (var.live_sync_image != null && var.live_sync_spark_image != null && var.live_sync_secret_version != null)
    error_message = "Enabling live sync requires pinned controller/Spark images and a numeric secret version."
  }
}

variable "live_sync_spark_image" {
  type    = string
  default = null
  validation {
    condition     = var.live_sync_spark_image == null ? true : can(regex("@sha256:[a-f0-9]{64}$", var.live_sync_spark_image))
    error_message = "Pin the Dataproc image by digest."
  }
}

variable "live_sync_secret_version" {
  type    = string
  default = null
  validation {
    condition     = var.live_sync_secret_version == null ? true : can(regex("^[1-9][0-9]*$", var.live_sync_secret_version))
    error_message = "Use an explicit Secret Manager version; payloads must never enter Terraform state."
  }
}

resource "google_project_iam_member" "live_submit" {
  project = var.project_id
  role    = google_project_iam_custom_role.spark_submit.name
  member  = "serviceAccount:${google_service_account.worker["sync"].email}"
}

resource "google_service_account_iam_member" "live_spark_act_as" {
  service_account_id = google_service_account.worker["spark"].name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.worker["sync"].email}"
}

resource "google_compute_subnetwork_iam_member" "live_spark_network" {
  subnetwork = google_compute_subnetwork.spark.name
  region     = var.region
  role       = "roles/compute.networkUser"
  member     = "serviceAccount:${google_service_account.worker["sync"].email}"
}

resource "google_storage_bucket_iam_member" "live_scratch" {
  bucket = google_storage_bucket.scratch.name
  role   = "roles/storage.objectUser"
  member = "serviceAccount:${google_service_account.worker["sync"].email}"
  condition {
    title      = "live-controller-scratch"
    expression = "resource.name == 'projects/_/buckets/${google_storage_bucket.scratch.name}' || resource.name.startsWith('projects/_/buckets/${google_storage_bucket.scratch.name}/objects/live/')"
  }
}

resource "google_storage_bucket_iam_member" "live_metadata" {
  for_each = { data = google_storage_bucket.data.name, scratch = google_storage_bucket.scratch.name }
  bucket   = each.value
  role     = "roles/storage.legacyBucketReader"
  member   = "serviceAccount:${google_service_account.worker["sync"].email}"
}

resource "google_storage_bucket_iam_member" "live_raw_reader" {
  bucket = google_storage_bucket.data.name
  role   = "roles/storage.objectViewer"
  member = "serviceAccount:${google_service_account.worker["sync"].email}"
  condition {
    title      = "live-controller-raw-reader"
    expression = "resource.name == 'projects/_/buckets/${google_storage_bucket.data.name}' || resource.name.startsWith('projects/_/buckets/${google_storage_bucket.data.name}/objects/raw/purpleair/') || resource.name.startsWith('projects/_/buckets/${google_storage_bucket.data.name}/objects/raw/airnow/')"
  }
}

resource "google_cloud_run_v2_job_iam_member" "live_recovery_observer" {
  location = var.region
  name     = google_cloud_run_v2_job.placeholder["live-sync"].name
  role     = "roles/run.viewer"
  member   = "serviceAccount:${google_service_account.worker["sync"].email}"
}
