# Run the wallet and explain its results

## Start here on Windows

In File Explorer open the project folder containing Demo.ps1. Click the address bar, type **powershell**, press Enter and run one command at a time. Use the original project folder on the prepared computer. On another PC, extract the ZIP first, follow the Windows setup in README through the frontend build, then install the official CLI and sign in with a GPU-enabled Kaggle account once.

```powershell
& .\.venv-win\Scripts\python.exe -m pip install kaggle==2.2.5 six==1.17.0
& .\.venv-win\Scripts\kaggle.exe auth login
```

If login exits early, see [Kaggle setup](KAGGLE_GPU.md). Never paste a token into the launcher. If Windows blocks a downloaded script, review its contents and follow your school's script policy. The username below means your Kaggle profile handle, never an email or password.

## 1. Show the saved results first

```powershell
.\Demo.ps1 -Mode Scores
```

This works offline after setup. It recalculates decisions from the archived model outputs. The columns show the default, previous agreement rule and new paired rule. TP means caught swap, TN means correctly cleared control, FP means false alarm and FN means missed swap. The development section prints changed cases. The holdout section prints all twelve. The same filenames occur in different batches. Batch 7 contains the original X06 pair and batch 8 is the new set.

## 2. Run the twelve photos on a real T4

```powershell
.\Demo.ps1 -Mode Live
```

1. Enter your Kaggle username when prompted. On a clean installation the launcher first retrieves selected images from the pinned public Swappir archives. It checks both the source hashes for downloaded images and the exact candidate hashes. A cached copy skips downloading. JPEG reproduction used Pillow 13.0.0.
2. Read the consent question. Type **YES** if authorized. Leave the window open. Two MPI processes search locally. A disposable wallet combines the exact matches and calls the same automatic endpoint used by Run GPU Scan.
3. Wait for Kaggle to allocate the GPU, run inference and return the authenticated scores. The script prints the new JSON path and comparison. No manual ZIP or browser transfer is needed. It uses quota and can take several minutes or fail if capacity is unavailable. A repeat of this sample is a replay.
4. For a local rehearsal without sending images run `.\Demo.ps1 -Mode Check`. It verifies the twelve candidate hashes, MPI matches and batch packaging. The first run can require internet to fetch the public sample.

## 3. Demonstrate the actual web app

```powershell
.\Demo.ps1
```

1. Enter your Kaggle username. Wait for application startup. Leave PowerShell open and visit [the wallet](http://127.0.0.1:8000). Select **New to the wallet? Create an account**. Register a demo account and sign in if prompted.
2. In **Vault** choose **Register an image**, select a demonstration JPEG and click **Register image**. The sample folder is `.wallet-work\balance\fresh-input` inside the project. If missing, run `.\Demo.ps1 -Mode Photos` in a second PowerShell window in this folder. Files ending in **-swap.jpg** are SimSwap manipulations. Files ending in **-real.jpg** are restored controls. Start with X01-swap.jpg.
3. In **Distributed scans** find **Authorized Instagram imports**. Choose that same file, leave the permalink blank, confirm permission, then click **Add authorized copy** and **Select only Instagram imports**. This creates a local search fixture. No Instagram account or live crawl is involved.
4. Select that registered image as the query. Choose two MPI ranks and **Run custom scan**. The exact match demonstrates retrieval. No pristine original is needed for this demo.
5. Open **Evidence**. Select **Face-swap review without original (paired crops, experimental)**. Keep **59%**. Check the provider is Kaggle, click **Reconnect GPU** if needed, confirm the public-data permission and click **Run GPU Scan**. Never send private photos this way. The GPU sees each candidate independently.
6. Check the score and label. Repeat with X01-real.jpg for a control. For a transparent error example use X03-swap.jpg from batch 8. Inspect results for the intended file if multiple matches appear.
7. Click **Prepare PDF**, then **Download PDF for review**. Review the report. **Download evidence ZIP with images** saves the full candidates locally. If you consent, tick the review box and select **Report to NCCIA**. It records a simulation only. Open **Audit trail**. Stop the server with Ctrl+C.

For the separate CUDA kernel demonstration, register **artifacts/demo/demo-probe.png**, run **General Scan**, and select **General image classifier (ViT)** in Evidence. Show the launch dimensions and timings. This synthetic example checks the kernel and does not measure face-swap accuracy.

## Explain it to the examiner

SHA-256 checks identical file bytes. A perceptual hash helps find similar pictures after small edits. MPI divides the search among CPU processes. CUDA lets an NVIDIA GPU process many calculations in parallel. The detector checks a face at three crop sizes and mirrors each crop. It combines scores from existing models. A score at or above 59 triggers review. The number is a decision score, not a probability of guilt or proof that the photo is fake.

The paired rule was designed with knowledge of all 96 older labels. Only the last twelve were held aside for this comparison. Both classes include GPEN restoration. Testing one more small sample from the same source cannot prove performance across other people, cameras or generators.
