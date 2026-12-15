# One-click GPU Scan

**Run GPU Scan** supports a local NVIDIA CUDA worker or an existing Colab API runtime whose terms permit the wallet's external web interface. The wallet validates and imports the result on the same scan. A browser notebook, manual ZIP exchange, and AI agent are unnecessary during a configured scan.

The wallet also supports free-quota Kaggle T4 batches for approved public research and synthetic inputs. [Kaggle T4 setup](KAGGLE_GPU.md)

## On a computer or lab machine with NVIDIA CUDA

Run the wallet on that machine. Install an NVIDIA CUDA build of PyTorch in a Python environment and install the dependencies for the chosen detector. The exact runtime package list is in [the GPU worker command](../scripts/colab_wallet_worker.py). Make sure `nvidia-smi` is on PATH. Before starting FastAPI, set `$env:SDW_LOCAL_CUDA = "1"` in PowerShell. Set `SDW_GPU_PYTHON` to the CUDA Python executable when it lives outside the wallet environment. Upload an image, run an MPI scan, and use **Evidence → Reconnect GPU → Run GPU Scan**. Subsequent jobs reuse the worker environment. This setting takes precedence over the Colab configuration. [PyTorch GPU setup](https://pytorch.org/get-started/locally/)

## Colab API setup for an approved runtime

Google’s free managed-runtime rules prohibit using an external web UI as the primary interface. For a free classroom demonstration, run `kaggle/automated_wallet_demo.ipynb` from the Colab notebook UI. Use the configuration below only for an instructor or organization allocation that explicitly permits external automation. [Google Colab free-runtime rules](https://research.google.com/colaboratory/faq.html#limitations)

1. Use a Google Cloud project where the **Colab API** (`colaboratory.googleapis.com`) is enabled. Authorize a user credential for the `https://www.googleapis.com/auth/colaboratory` scope. Provision or select an eligible GPU runtime through the official API, and record its `runtimes/<runtime-id>` name. The project's administrator can supply both the credential setup and runtime name if the course provides them. [Colab runtime API](https://developers.google.com/colab/api/reference/rest/v1beta/runtimes)
2. Install the wallet's optional dependencies in the same environment that runs FastAPI.

   ```powershell
   & $walletPython -m pip install -r backend/colab-requirements.txt
   $env:SDW_COLAB_RUNTIME = "runtimes/your-api-runtime-id"
   $env:SDW_COLAB_QUOTA_PROJECT = "your-api-enabled-project-id"
   $env:SDW_COLAB_APPROVED_RUNTIME = "1"
   ```

3. Install the Google Cloud CLI and Chrome on the computer running the wallet. If the CLI is outside PATH, set `SDW_GCLOUD` to its executable or the SDK's `bin\gcloud.cmd` on Windows. Start FastAPI from the configured shell and open the wallet directly on `http://127.0.0.1:8000`. The wallet checks existing Google authorization first. [Google Cloud CLI authorization](https://docs.cloud.google.com/sdk/gcloud/reference/auth/application-default/login)

4. Open the scan's **Evidence** tab, choose a detector, approve processing the selected candidates and click **Run GPU Scan**. If Google authorization is needed, the wallet opens Chrome. Sign into the Google account with access to the approved allocation, approve Google's request and return to the wallet. It checks CUDA and resumes the same scan automatically. The Cloud CLI keeps the wallet's credentials in a separate per-user configuration directory outside the project. For SFace, confirm the trusted original separately. The classifier modes send the verified candidate bytes alone. Use the localhost wallet with a single trusted workstation operator because Google authorization belongs to the workstation account.

If Google asks for a quota project, use the project where you enabled the Colab API and have permission to use services. Setting `SDW_COLAB_QUOTA_PROJECT` applies only to the wallet process. If Google requests billing or a paid plan, stop and use the existing manual notebook path or an instructor-provided free runtime.

The wallet uses Google's authenticated HTTPS and WSS runtime connection. It confirms CUDA before transfer. It stages the input encrypted with a per-job AES-GCM key, then decrypts it into a remote temporary directory for the worker. The worker and wallet clean up temporary files. If the service cannot be reached for cleanup, encrypted input that never started requires the per-job key. This does not promise immediate erasure on an unreachable runtime. Public model weights may remain cached for reuse.

**Connected** means the configured GPU runtime answered the connection check. **Processing** shows actual stages from preparation to validated import. **Disconnected** indicates a broken session, authorization, or connection. **Unavailable** covers missing setup, reported quota or capacity limits, and a failed CUDA probe. **Reconnect GPU** checks the same runtime and refreshes its credentials. When Google reclaims that runtime the operator must supply another eligible runtime name. The wallet neither purchases GPU access nor provisions runtimes. Use an existing free allocation.

If the browser loses its request, the same job ID can return the existing result. If the Colab WebSocket disconnects during inference, the wallet looks for the original job's completion marker and fetches one result without submitting again. Server restart or runtime loss can leave an unknowable outcome. After a restart the single-process wallet marks its in-flight jobs failed and asks the operator to start a new job with fresh consent. Run the local wallet as one server process.

For a genuine T4 verification run `python -m scripts.verify_colab_live` from the authorized wallet environment with MPI enabled. It drives a disposable wallet with the packaged synthetic probe, verifies the automatic import, and records the NVIDIA device log, CUDA timings, and scores only after success. The [loopback results](../artifacts/gpu-automation/loopback-results.json) record the encrypted transfer, interrupted WebSocket recovery, import, and cleanup with a local test service. The **Manual GPU job** controls and the separate automated synthetic demo remain available.

The free Colab synthetic notebook was rerun on a Tesla T4 and completed GPU scoring and wallet import inside the notebook. The run includes custom CUDA kernel timings, a pixel-by-pixel CPU comparison, and an evidence PDF and simulated handoff. [Observed T4 evidence](../artifacts/gpu-automation/notebook-t4-observed.json)

The wallet's Chrome launch and authorization routing were tested locally with a substitute for the CLI. The first-click OAuth-to-GPU flow still needs a live scan on an eligible allocation. The free Colab notebook proof uses synthetic inputs and supplies no new face-swap holdout metrics.
