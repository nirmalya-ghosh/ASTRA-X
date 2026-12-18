# Private workspace boundary

Use ASTRA-X on a trusted local machine. By default there is no login. ASTRAX_WORKSPACE_KEY enables one shared workspace secret, with an eight-hour signed browser cookie or bearer token. All authenticated users share the data. There are no per-user dataset permissions. Restrict access to uploaded files, the database, exports and service logs.

Keep folder imports disabled unless a dedicated input directory is configured. Do not upload untrusted archives or expose the app to the public internet. Upload, archive and process-local write limits do not bound decoded image memory, total disk use or distributed workloads. Production use requires identity-based access controls, quotas, cleanup, protected secrets, worker isolation and tested backups.

The optional SkyBoT lookup transmits coordinates and observation time. Configured LLM services may receive prompt and candidate data. Keep private observations out of third-party services unless authorized. Report suspected issues privately to the repository owner without including credentials or private FITS files.
