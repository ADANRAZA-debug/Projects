import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { Archive, ArrowRight, Cpu, Database, FileCheck2, Fingerprint, LockKeyhole, LogOut, ScanSearch, ShieldCheck, Upload } from "lucide-react";
import "./styles.css";

type ImageEntry = { id: string; filename: string; sha256: string; phash: string; file_size: number; uploaded_at: string };
type Source = { source_id?: string; source_category: string; available: boolean; candidate_count: number; skipped_count?: number };
type InstagramItem = { image_id: string; filename: string; post_url: string | null };
type Rank = { rank: number; processed_count: number; qualified_count: number; worker_time_ms: number };
type Scan = { id: string; image_id: string; mode: string; mpi_ranks: number; wall_time_ms: number; created_at: string };
type ScanDetail = { scan: Scan; details: { source_statuses: Source[]; rank_stats: Rank[]; total_candidates: number } | null };
type Candidate = { id: string; source_category: string; source_ref: string; source_url: string | null; is_simulated: boolean; verified: boolean; similarity: number; exact: boolean; score: number | null; label: string | null; model: string | null; sha256: string; review_recommended: boolean; recovered_alignment: boolean; reference?: { cosine: number | null; label: string; threshold: number; model: string; device: string } | null; forensics: { status: string; gps_tags_present?: boolean; camera_model?: string; editing_software?: string; captured_at?: string; modified_at?: string; flags: string[] } };
type Review = { outcome: string; gpu_state: string; threshold: number | null; image: { filename: string; integrity: string }; candidates: Candidate[] };
type Report = { report_id: string; pdf_sha256: string; download_path: string; package_path: string; ready_for_review: boolean; status: string };
type Audit = { id: number; event_type: string; created_at: string; curr_hash: string };
type ColabStatus = { state: "Connected" | "Processing" | "Disconnected" | "Unavailable"; message: string; provider?: string; configured?: boolean; authorization_required?: boolean; job?: { id: string; status: string } | null };
const sources: Record<string, string> = { surface_web: "Surface web (simulated)", social_media: "Social media (simulated)", deep_web: "Deep web (simulated)", dark_web: "Dark web (simulated)", instagram: "Authorized Instagram imports" };
const tabs = ["Vault", "Distributed scans", "Evidence", "Audit trail"] as const;
type Tab = typeof tabs[number];

async function request(path: string, token = "", options: RequestInit = {}) {
  const headers = new Headers(options.headers);
  if (token) headers.set("Authorization", "Bearer " + token);
  if (typeof options.body === "string") headers.set("Content-Type", "application/json");
  const response = await fetch("/api" + path, { ...options, headers });
  if (!response.ok) {
    const error = await response.json().catch(() => ({}));
    throw new Error(typeof error.detail === "string" ? error.detail : "The request could not be completed.");
  }
  return response;
}

function download(blob: Blob, filename: string) {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function noFaceScores(review: Review) {
  return review.candidates.length > 0 && review.candidates.every(
    c => c.score === null && c.label === "Uncertain / No supported face detected"
  );
}

function Panel({ title, icon, children }: { title: string; icon: ReactNode; children: ReactNode }) {
  return <section className="panel"><h2>{icon}{title}</h2>{children}</section>;
}

function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem("sdwToken") || "");
  const [tab, setTab] = useState<Tab>("Vault");
  const [images, setImages] = useState<ImageEntry[]>([]);
  const [instagram, setInstagram] = useState<InstagramItem[]>([]);
  const [scans, setScans] = useState<Scan[]>([]);
  const [selected, setSelected] = useState("");
  const [signUp, setSignUp] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [verify, setVerify] = useState<{ status: string; receipt: { status: string; stored_root?: string; changed_chunk_indexes?: number[] } }>();
  const [mode, setMode] = useState<"general" | "custom">("general");
  const [scope, setScope] = useState(Object.keys(sources).filter(source => source !== "instagram"));
  const [ranks, setRanks] = useState(2);
  const [scan, setScan] = useState<ScanDetail>();
  const [review, setReview] = useState<Review>();
  const [jobId, setJobId] = useState("");
  const [detector, setDetector] = useState("gend_context");
  const [cutoffInput, setCutoffInput] = useState("");
  const decisionThreshold = cutoffInput === "" ? null : Number(cutoffInput);
  const validCutoff = decisionThreshold === null || (Number.isFinite(decisionThreshold) && decisionThreshold >= 0 && decisionThreshold <= 100);
  const defaultCutoff = detector.startsWith("gend") && detector !== "gend_grace" ? 59 : 50;
  const [includeOriginal, setIncludeOriginal] = useState(false);
  const [authorizeProcessing, setAuthorizeProcessing] = useState(false);
  const [authorizeColab, setAuthorizeColab] = useState(false);
  const [colab, setColab] = useState<ColabStatus>({ state: "Unavailable", message: "Checking the configured GPU." });
  const [report, setReport] = useState<Report>();
  const [downloaded, setDownloaded] = useState(false);
  const [consent, setConsent] = useState(false);
  const [portal, setPortal] = useState("");
  const [audit, setAudit] = useState<Audit[]>([]);
  const [chain, setChain] = useState<{ status: string; total_records: number }>();
  const selectedImage = images.find(image => image.id === selected);
  const hasImportedCandidates = review?.candidates.some(candidate => !candidate.is_simulated);
  const usesKaggle = colab.provider === "Kaggle GPU";
  const automaticDetector = ["gend_rescue", "gend_review", "gend_deepguard", "gend_context", "gend_consensus", "gend_paired"].includes(detector);

  async function work(label: string, action: () => Promise<void>) {
    setError(""); setMessage(""); setBusy(label);
    try { await action(); }
    catch (cause) { setError(cause instanceof Error ? cause.message : String(cause)); }
    finally { setBusy(""); }
  }

  async function refresh(openLink = false) {
    const [newImages, newScans, newInstagram] = await Promise.all([
      request("/vault/images", token).then(r => r.json() as Promise<ImageEntry[]>),
      request("/scans", token).then(r => r.json() as Promise<Scan[]>),
      request("/sources/instagram", token).then(r => r.json() as Promise<InstagramItem[]>),
    ]);
    setImages(newImages); setScans(newScans); setInstagram(newInstagram);
    const linked = openLink && newScans.find(s => s.id === new URLSearchParams(location.search).get("scan"));
    if (linked) {
      await loadScan(linked.id);
      setTab("Evidence");
      return;
    }
    setSelected(current => newImages.some(image => image.id === current) ? current : newImages[0]?.id || "");
  }
  useEffect(() => { if (token) void work("Loading wallet", () => refresh(true)); }, [token]);

  async function authenticate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    await work(signUp ? "Creating account" : "Signing in", async () => {
      if (signUp) await request("/auth/register", "", { method: "POST", body: JSON.stringify(Object.fromEntries(data)) });
      const login = new URLSearchParams({ username: String(data.get("username")), password: String(data.get("password")) });
      const session = await request("/auth/login", "", { method: "POST", body: login }).then(r => r.json());
      sessionStorage.setItem("sdwToken", session.access_token);
      setToken(session.access_token);
    });
  }

  async function loadScan(scanId: string) {
    const [details, evidence] = await Promise.all([
      request("/scans/" + scanId, token).then(r => r.json()),
      request("/evidence/scans/" + scanId + "/review", token).then(r => r.json()),
    ]);
    const synthetic = evidence.candidates.length > 0 &&
      evidence.candidates.every((c: Candidate) => c.is_simulated);
    if (scan?.scan.id !== scanId || noFaceScores(evidence)) {
      const importsOnly = evidence.candidates.length > 0 && evidence.candidates.every((c: Candidate) => c.source_ref.startsWith("IG-LOCAL/"));
      setSelected(details.scan.image_id);
      setVerify(undefined);
      if (importsOnly && details.scan.mode.toLowerCase() === "custom") {
        setMode("custom"); setScope(["instagram"]); setRanks(details.scan.mpi_ranks);
      }
      setDetector(synthetic || noFaceScores(evidence) ? "general" : importsOnly ? "gend_paired" : "gend_context");
      setCutoffInput("");
    }
    setScan(details); setReview(evidence); setReport(undefined); setConsent(false); setDownloaded(false); setPortal("");
    setAuthorizeProcessing(false); setIncludeOriginal(false); setAuthorizeColab(false);
    setJobId(sessionStorage.getItem("sdwJob-" + scanId) || "");
  }

  const evidenceScan = scan?.scan.id;
  useEffect(() => {
    if (!token || tab !== "Evidence" || !evidenceScan) return;
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout>;
    async function updateStatus() {
      try {
        const current: ColabStatus = await request("/gpu-jobs/automatic/status?scan_id=" + encodeURIComponent(evidenceScan!), token).then(r => r.json());
        if (cancelled) return;
        setColab(current);
        const key = "sdwAutoJob-" + evidenceScan;
        if (current.job?.id === sessionStorage.getItem(key) && current.job?.status === "completed") {
          sessionStorage.removeItem(key);
          await loadScan(evidenceScan!);
          if (!cancelled) setMessage("GPU job completed and verified. Check the outcome for each candidate.");
        }
      } catch {
        if (!cancelled) setColab(current => ({ ...current, state: "Disconnected", message: "Cannot reach the wallet. Reconnecting does not resend this GPU job." }));
      } finally {
        if (!cancelled) timer = setTimeout(updateStatus, 4000);
      }
    }
    void updateStatus();
    return () => { cancelled = true; clearTimeout(timer); };
  }, [token, tab, evidenceScan]);

  async function changeTab(next: Tab) {
    setTab(next); setError(""); setMessage("");
    if (next === "Evidence" && !scan && scans[0]) await work("Loading evidence", () => loadScan(scans[0].id));
    if (next === "Audit trail") await work("Loading audit trail", async () => {
      setAudit(await request("/audit/logs", token).then(r => r.json()));
    });
  }

  if (!token) return <main className="auth"><div className="auth-identity"><div className="brand"><ShieldCheck size={27}/> Secure Digital Wallet</div><h1>Private images.<br/>Verifiable evidence.</h1><p>Register images, search authorized collections and build an evidence record for review.</p><div className="auth-feature"><LockKeyhole size={20}/> Encrypted vault</div><div className="auth-feature"><Cpu size={20}/> Distributed image matching</div></div><section className="auth-form"><h2>{signUp ? "Create your account" : "Sign in to your vault"}</h2><form onSubmit={authenticate}>
    <label>Username<input required autoComplete="username" name="username"/></label>
    {signUp && <label>Email address<input required autoComplete="email" name="email" type="email"/></label>}
    <label>Password<input required autoComplete={signUp ? "new-password" : "current-password"} name="password" type="password" minLength={6}/></label>
    <button className="primary" disabled={!!busy}>{busy || (signUp ? "Create account" : "Sign in")}<ArrowRight size={17}/></button>
    {error && <div className="alert error" role="alert">{error}</div>}
  </form><button className="quiet" onClick={() => { setSignUp(!signUp); setError(""); }}>{signUp ? "Already registered? Sign in" : "New to the wallet? Create an account"}</button></section></main>;

  const tabIcons = [Archive, ScanSearch, FileCheck2, Fingerprint];
  return <div className="shell"><aside><div className="brand"><ShieldCheck size={25}/><span>Secure Digital<br/>Wallet</span></div><nav aria-label="Wallet sections">{tabs.map((item, index) => {
    const Icon = tabIcons[index];
    return <button key={item} className={tab === item ? "active" : ""} aria-current={tab === item ? "page" : undefined} onClick={() => void changeTab(item)}><Icon size={19}/>{item}</button>;
  })}</nav><button className="logout" disabled={!!busy} onClick={() => void work("Signing out", async () => {
    await request("/auth/logout", token, { method: "POST" });
    sessionStorage.removeItem("sdwToken"); window.location.reload();
  })}><LogOut size={17}/> Sign out</button></aside><main className="workspace">
    <header><div className="eyebrow"><ShieldCheck size={16}/> PRIVATE WORKSPACE</div><h1>{tab}</h1></header>
    {busy && <div role="status" className="alert running">{busy}…</div>}
    {error && <div role="alert" className="alert error">{error}</div>}
    {message && <div role="status" className="alert">{message}</div>}

    {tab === "Vault" && <>
      <div className="tiles"><div><Archive/><span>Registered images</span><strong>{images.length}</strong></div><div><ScanSearch/><span>Completed scans</span><strong>{scans.length}</strong></div><div><LockKeyhole/><span>New originals</span><strong>AES-256</strong></div></div>
      <Panel title="Register an image" icon={<Upload size={20}/>}><form className="inline" onSubmit={event => {
        event.preventDefault(); const form = event.currentTarget; const body = new FormData(form);
        void work("Encrypting and fingerprinting", async () => {
          const entry = await request("/vault/upload", token, { method: "POST", body }).then(r => r.json());
          await refresh(); setSelected(entry.id); setVerify(undefined); form.reset(); setMessage("Image registered and sealed.");
        });
      }}><input aria-label="Image file" required type="file" name="file" accept="image/jpeg,image/png,image/webp"/><button className="primary" disabled={!!busy}>Register image</button></form><p className="hint">JPEG, PNG or WebP · up to 10 MB</p></Panel>
      <Panel title="Registered images" icon={<Database size={20}/>}>
        {images.length ? <><label>Select an image<select value={selected} onChange={e => { setSelected(e.target.value); setVerify(undefined); }}>{images.map(image => <option key={image.id} value={image.id}>{image.filename}{instagram.some(i => i.image_id === image.id) ? " (authorized import)" : ""}</option>)}</select></label>
          {selectedImage && <dl className="facts"><dt>SHA-256</dt><dd>{selectedImage.sha256}</dd><dt>64-bit pHash</dt><dd>{selectedImage.phash}</dd><dt>Uploaded</dt><dd>{new Date(selectedImage.uploaded_at).toLocaleString()}</dd></dl>}
          <div className="actions"><button disabled={!!busy || !selected} onClick={() => void work("Verifying original", async () => {
            setVerify(await request("/vault/images/" + selected + "/verify", token).then(r => r.json()));
          })}>Verify integrity</button><button className="primary" onClick={() => void changeTab("Distributed scans")}>Scan image <ArrowRight size={17}/></button>
          <button className="danger" disabled={!!busy} onClick={() => { if (window.confirm("Delete this private image and its scan records?")) void work("Deleting image", async () => {
            await request("/vault/images/" + selected, token, { method: "DELETE" }); setVerify(undefined); setScan(undefined); setReview(undefined); await refresh();
          }); }}>Delete image</button></div>
          {verify && <><div className="alert">{verify.status} · {verify.receipt.status.replaceAll("_", " ").toLowerCase()}{verify.receipt.changed_chunk_indexes?.length ? " · Changed chunks " + verify.receipt.changed_chunk_indexes.join(", ") : ""}</div>{verify.receipt.stored_root && <dl className="facts"><dt>Receipt Merkle root</dt><dd>{verify.receipt.stored_root}</dd></dl>}</>}</> : <p className="empty">Register an image to create its first integrity receipt.</p>}
      </Panel>
    </>}

    {tab === "Distributed scans" && <>
      <Panel title="Scan setup" icon={<ScanSearch size={20}/>}>
        <div className="fields"><label>Registered image<select value={selected} onChange={e => setSelected(e.target.value)}>{!images.length && <option value="">Register an image first</option>}{images.map(image => <option key={image.id} value={image.id}>{image.filename}{instagram.some(i => i.image_id === image.id) ? " (authorized import)" : ""}</option>)}</select></label>
        <label>MPI ranks<select value={ranks} onChange={e => setRanks(Number(e.target.value))}>{[1,2,4].map(rank => <option key={rank}>{rank}</option>)}</select></label></div>
        <div className="actions segment"><button className={mode === "general" ? "chosen" : ""} onClick={() => setMode("general")}>General Scan</button><button className={mode === "custom" ? "chosen" : ""} onClick={() => setMode("custom")}>Custom Scan</button></div>
        <fieldset><legend>Source scope</legend><div className="checks">{Object.entries(sources).map(([key, label]) => <label key={key}><input type="checkbox" checked={mode === "general" ? key !== "instagram" || instagram.length > 0 : scope.includes(key)} disabled={mode === "general" || !!busy} onChange={e => setScope(e.target.checked ? [...scope, key] : scope.filter(item => item !== key))}/>{label}</label>)}</div></fieldset>
        <p className="hint">Exact SHA-256 or at least 60% pHash similarity qualifies for analysis.</p>
        <button className="primary" disabled={!!busy || !selected || (mode === "custom" && !scope.length)} onClick={() => void work("MPI ranks are searching the selected collections", async () => {
          const operationId = crypto.randomUUID();
          const polling = new AbortController();
          const timer = window.setInterval(() => {
            void request("/scans/progress/" + operationId, token, { signal: polling.signal })
              .then(response => response.json())
              .then(({stage}) => { if (stage && !polling.signal.aborted) setBusy(stage); })
              .catch(() => { /* The scan response carries operation errors. */ });
          }, 350);
          let data;
          try {
            data = await request("/scans/" + mode, token, { method: "POST", body: JSON.stringify({
              image_id: selected, mpi_ranks: ranks, categories: scope, operation_id: operationId,
            }) }).then(r => r.json());
          } finally {
            window.clearInterval(timer);
            polling.abort();
          }
          setBusy("Loading scan results");
          await refresh(); await loadScan(data.scan_id);
        })}>Run {mode} scan <ArrowRight size={17}/></button>
      </Panel>
      <Panel title="Authorized Instagram imports" icon={<Database size={20}/>}>
        <p className="hint">Upload a copy you have permission to use in the vault, then add it to this collection. A permalink records provenance. The scan reads the imported file locally.</p>
        <form onSubmit={event => {
          event.preventDefault(); const form = event.currentTarget; const entries = new FormData(form);
          void work("Adding authorized source", async () => {
            await request("/sources/instagram", token, { method: "POST", body: JSON.stringify({
              image_id: entries.get("image_id"), post_url: entries.get("post_url"), authorized: entries.has("authorized"),
            }) });
            await refresh(); form.reset(); setScope(current => current.includes("instagram") ? current : [...current, "instagram"]);
            setMessage("Image added to the authorized Instagram collection.");
          });
        }}>
          <div className="fields"><label>Imported image<select name="image_id" required defaultValue=""><option value="" disabled>Select a registered copy</option>{images.filter(image => !instagram.some(item => item.image_id === image.id)).map(image => <option key={image.id} value={image.id}>{image.filename}{instagram.some(i => i.image_id === image.id) ? " (authorized import)" : ""}</option>)}</select></label>
          <label>Instagram permalink (optional)<input name="post_url" type="url" maxLength={512} placeholder="https://www.instagram.com/p/…/"/></label></div>
          <label className="consent"><input type="checkbox" name="authorized" required/> I have permission to use this copy in my local search collection.</label>
          <button disabled={!!busy || images.length === instagram.length}>Add authorized copy</button>
        </form>
        {instagram.map(item => <div key={item.image_id} className="actions"><strong>{item.filename}</strong><span className="tag">{item.post_url ? "Permalink recorded" : "Local fixture"}</span><button disabled={!!busy} onClick={() => void work("Removing authorized source", async () => {
          await request("/sources/instagram/" + item.image_id, token, { method: "DELETE" }); await refresh();
        })}>Remove from collection</button></div>)}
        {!!instagram.length && <button disabled={!!busy} onClick={() => { setMode("custom"); setScope(["instagram"]); }}>Select only Instagram imports</button>}
      </Panel>
      <Panel title="Scan activity" icon={<Cpu size={20}/>}>{scans.length ? <>
        <label>Recent scans<select value={scan?.scan.id || ""} onChange={e => { const id = e.target.value; if (id) void work("Loading scan", () => loadScan(id)); }}>
          <option value="" disabled>Select a scan</option>{scans.map(item => <option key={item.id} value={item.id}>{new Date(item.created_at).toLocaleString()} · {item.mode} · {item.mpi_ranks} rank(s)</option>)}
        </select></label>
        {scan && <><p><strong>{review?.outcome}</strong> · {scan.scan.wall_time_ms} ms · {scan.details?.total_candidates ?? "—"} candidates</p>
          <div className="checks">{scan.details?.source_statuses.map(source => <span className="tag" key={source.source_id || source.source_category}>{sources[source.source_id || source.source_category]} · {source.available ? (source.candidate_count - (source.skipped_count ?? 0)) + " checked" : "inaccessible"}{!!source.skipped_count && " · " + source.skipped_count + " skipped"}</span>)}</div>
          <div className="table-wrap"><table><thead><tr><th>Rank</th><th>Processed</th><th>Qualified</th><th>Worker ms</th></tr></thead><tbody>{scan.details?.rank_stats.map(rank => <tr key={rank.rank}><td>{rank.rank}</td><td>{rank.processed_count}</td><td>{rank.qualified_count}</td><td>{rank.worker_time_ms}</td></tr>)}</tbody></table></div>
          <button onClick={() => void changeTab("Evidence")}>Review matches <ArrowRight size={17}/></button></>}</> : <p className="empty">Completed scans and rank work appear here.</p>}</Panel>
    </>}

    {tab === "Evidence" && (scan && review ? <>
      <Panel title="Candidate analysis" icon={<Cpu size={20}/>}><p><strong>{review.outcome}</strong> · {review.image.filename}</p>
        <div className="checks"><span className="tag">{review.gpu_state}</span>{review.threshold !== null && <span className="tag">Threshold {review.threshold}%</span>}<span className="tag">Integrity {review.image.integrity}</span></div>
        {review.threshold !== null && <p className="hint">Genuine photos can score high and face swaps can score low. Review the source and other evidence before drawing a conclusion.</p>}
        {noFaceScores(review) && colab.state !== "Processing" &&
          <p className="alert" role="status">The GPU finished. The face detector found no supported faces, so no scores were produced. For graphics, select General image classifier (ViT), confirm permission and click Run GPU Scan. The cutoff above belongs to the previous job. A new scan uses the cutoff below.</p>}
        {!!review.candidates.length && <>
        {review.candidates.some(c => !c.verified) && <p role="alert" className="alert">A match is unavailable or failed verification. Open Distributed scans and run a fresh scan with the current authorized sources.</p>}
        <div className="actions"><label>Detector <select aria-label="Detector" value={detector} onChange={event => {
          setDetector(event.target.value); setCutoffInput(""); setIncludeOriginal(false); setAuthorizeColab(false);
        }}><option value="reference">Compare with original (SFace)</option><option value="gend_paired">Face-swap review without original (paired crops, experimental)</option><option value="gend_consensus">Face-swap review without original (DINOv3 view agreement)</option><option value="gend_context">Face-swap review without original (DeepGuard + medium crops)</option><option value="gend_deepguard">Face-swap review without original (with DeepGuard)</option><option value="gend_review">Face-swap review without original (GenD + GRACE + DINOv3)</option><option value="gend_rescue">Face swaps without original (GenD + DINOv3)</option><option value="gend">Face swaps without original (GenD)</option><option value="gend_grace">Portrait-video frames without original (GenD + GRACE)</option><option value="still_photo">Still photos without original (GenD + GRACE + DINOv3)</option><option value="face_swap">Face swaps (DeepGuard B4)</option><option value="general">General image classifier (ViT)</option></select></label>
        {detector !== "reference" && <label>Classification cutoff (%) <input type="number" min="0" max="100" step="any" value={cutoffInput} placeholder={String(defaultCutoff)} disabled={!!busy || colab.state === "Processing"} onChange={event => setCutoffInput(event.target.value)}/></label>}
        <button className="primary" disabled={review.candidates.some(c => !c.verified) || !validCutoff || !!busy || (!colab.authorization_required && colab.state !== "Connected") || !authorizeColab || (detector === "reference" && (!includeOriginal || usesKaggle))} onClick={() => void work(colab.authorization_required ? "Waiting for Google sign-in in Chrome" : "Running GPU scan", async () => {
          if (colab.authorization_required) {
            const status: ColabStatus = await request("/gpu-jobs/automatic/google-login", token, { method: "POST" }).then(r => r.json());
            setColab(status);
            if (status.state !== "Connected") throw new Error(status.message);
            setBusy("Running GPU scan");
          }
          const key = "sdwAutoJob-" + scan.scan.id;
          const previous = sessionStorage.getItem(key);
          const terminal = colab.job?.id === previous && colab.job?.status !== "running";
          const operation = (terminal ? null : previous) || crypto.randomUUID();
          sessionStorage.setItem(key, operation);
          const result = await request("/gpu-jobs/automatic/run", token, { method: "POST", body: JSON.stringify({
            scan_id: scan.scan.id, detector, include_original: includeOriginal, authorize_processing: true, operation_id: operation,
            public_research_inputs: usesKaggle, decision_threshold: decisionThreshold,
          }) }).then(r => r.json());
          if (result.status === "completed") {
            sessionStorage.removeItem(key);
            await loadScan(scan.scan.id);
            setMessage("GPU job completed and verified. Check the outcome for each candidate.");
          }
        })}>Run GPU Scan</button>
        <button disabled={!!busy || colab.state === "Processing"} onClick={() => void work("Checking the GPU connection", async () => {
          const status = await request("/gpu-jobs/automatic/reconnect", token, { method: "POST" }).then(r => r.json());
          setColab(current => ({ ...current, ...status }));
        })}>Reconnect GPU</button></div>
        <p className="hint" role="status"><strong>{busy === "Waiting for Google sign-in in Chrome" ? busy : colab.state}</strong> · {colab.message}</p>
        {colab.authorization_required && <p className="hint">Run GPU Scan opens Google sign-in in Chrome. After you approve access, the wallet starts the scan automatically.</p>}
        {colab.configured && <label className="consent"><input type="checkbox" checked={authorizeColab} onChange={event => setAuthorizeColab(event.target.checked)}/> {usesKaggle ? "These candidates are synthetic or publicly redistributable research images. I authorize sending them to a private Kaggle batch." : `I have permission to process these candidate images${detector === "reference" ? " and the original" : ""} on ${colab.provider || "the configured GPU"}.`}</label>}
        {detector === "reference" && <label className="consent"><input type="checkbox" checked={includeOriginal} onChange={event => { setIncludeOriginal(event.target.checked); setAuthorizeColab(false); }}/> Include the decrypted original for the SFace comparison.</label>}
        <details><summary>Manual GPU job</summary>
        <p className="hint">Manual result ZIPs are available for preview. Run automatic GPU classification to enable simulated handoff.</p>
        {automaticDetector && <p className="hint">Use Run GPU Scan for corroborated GenD detection.</p>}
        <button disabled={!validCutoff || !!busy || automaticDetector || (detector === "reference" && !includeOriginal) || (hasImportedCandidates && !authorizeProcessing)} onClick={() => void work("Packaging authorized candidates", async () => {
          const response = await request("/gpu-jobs/export", token, { method: "POST", body: JSON.stringify({scan_id: scan.scan.id, detector, include_original: includeOriginal, authorize_processing: authorizeProcessing, decision_threshold: decisionThreshold}) });
          const id = response.headers.get("X-GPU-Job-Id") || "";
          setJobId(id); sessionStorage.setItem("sdwJob-" + scan.scan.id, id); download(await response.blob(), "gpu_job.zip");
          setIncludeOriginal(false); setAuthorizeProcessing(false);
        })}>Export GPU job</button>
        {hasImportedCandidates && <label className="consent"><input type="checkbox" checked={authorizeProcessing} onChange={event => setAuthorizeProcessing(event.target.checked)}/> Include readable copies of imported candidates. I have permission to process these images on the chosen GPU.</label>}
        <form className="inline" onSubmit={event => {
          event.preventDefault(); const body = new FormData(event.currentTarget); body.delete("job_id");
          void work("Importing GPU results", async () => {
            await request("/gpu-jobs/import/" + encodeURIComponent(jobId.trim()), token, { method: "POST", body });
            await loadScan(scan.scan.id); setMessage("Unverified results are available in the evidence preview.");
          });
        }}><input aria-label="GPU job ID" required name="job_id" placeholder="GPU job ID" value={jobId} onChange={e => setJobId(e.target.value)}/><input aria-label="GPU result archive" required type="file" name="file" accept=".zip,application/zip"/><button disabled={!!busy}>Import results</button></form></details></>}
        {review.candidates.map(candidate => <details key={candidate.id} className="candidate"><summary><strong>{candidate.source_ref}</strong><span>{candidate.similarity}% {candidate.exact ? "· exact" : "· pHash"} · {candidate.score === null ? (candidate.reference?.label || candidate.label || "GPU pending") : candidate.score.toFixed(2) + "% deepfake likelihood"}</span></summary>
          <dl className="facts"><dt>Source</dt><dd>{candidate.source_url || (candidate.is_simulated ? "Simulated collection" : "Authorized local import")}</dd><dt>Evidence SHA-256</dt><dd>{candidate.sha256 || "Unavailable"} · {candidate.verified ? "verified" : "unverified"}</dd><dt>Classification</dt><dd>{candidate.label || "Pending"}</dd><dt>Model</dt><dd>{candidate.model || "Pending"}</dd><dt>EXIF</dt><dd>{candidate.forensics.status}</dd><dt>GPS tags</dt><dd>{candidate.forensics.gps_tags_present == null ? "Unavailable" : candidate.forensics.gps_tags_present ? "Present" : "Absent"}</dd>{(["camera_model", "editing_software", "captured_at", "modified_at"] as const).map(field => candidate.forensics[field] && <div key={field}><dt>{field.replaceAll("_", " ")}</dt><dd>{candidate.forensics[field]}</dd></div>)}</dl>
          {candidate.review_recommended && <p className="hint">{candidate.recovered_alignment ? "Face aligned on a retry. Manual review recommended." : "The score is close to the cutoff. Manual review recommended."}</p>}
          {candidate.reference && <p className="hint">{candidate.reference.model} on {candidate.reference.device} · {candidate.reference.label}{candidate.reference.cosine !== null && <> · Cosine {candidate.reference.cosine.toFixed(3)} · Review cutoff {candidate.reference.threshold.toFixed(2)}</>}. Compare against the trusted original of the same photo before drawing a conclusion.</p>}
          {!!candidate.forensics.flags.length && <ul>{candidate.forensics.flags.map(flag => <li key={flag}>{flag}</li>)}</ul>}</details>)}
      </Panel>
      <Panel title="NCCIA evidence package" icon={<FileCheck2 size={20}/>}>
        <p>Prepare a private PDF, review it, then record consent for the simulated handoff.</p>
        <div className="actions"><button className="primary" disabled={!!busy} onClick={() => void work("Preparing evidence PDF", async () => {
          setReport(await request("/evidence/scans/" + scan.scan.id + "/reports", token, { method: "POST" }).then(r => r.json()));
          setConsent(false); setDownloaded(false); setPortal("");
        })}>Prepare PDF</button>
        {report && <button disabled={!!busy} onClick={() => void work("Downloading evidence PDF", async () => {
          const response = await request(report.download_path.replace(/^\/api/, ""), token); download(await response.blob(), "wallet-evidence.pdf"); setDownloaded(true);
        })}>Download PDF for review</button>}
        {report?.ready_for_review && <button disabled={!!busy} onClick={() => void work("Downloading full-resolution evidence", async () => {
          const response = await request(report.package_path.replace(/^\/api/, ""), token);
          download(await response.blob(), "wallet-evidence.zip");
        })}>Download evidence ZIP with images</button>}</div>
        {report && <dl className="facts"><dt>PDF SHA-256</dt><dd>{report.pdf_sha256}</dd></dl>}
        {report && !report.ready_for_review && <p className="hint">{report.status === "preview_integrity_failed" ? "Evidence integrity must pass before handoff." : report.status === "preview_unscored_gpu" ? "The classifier could not score any candidate. Review the evidence before proceeding." : "Run automatic GPU classification and prepare a fresh PDF to enable handoff."}</p>}
        {report?.ready_for_review && <><label className="consent"><input type="checkbox" disabled={!downloaded} checked={consent} onChange={e => setConsent(e.target.checked)}/> I reviewed the PDF and consent to a simulated NCCIA handoff.</label>
        <button disabled={!!busy || !consent} onClick={() => void work("Recording consent", async () => {
          const handoff = await request("/evidence/reports/" + report.report_id + "/consent", token,
            { method: "POST", body: JSON.stringify({ reviewed: true, consent: true, pdf_sha256: report.pdf_sha256 }) }).then(r => r.json());
          setPortal(handoff.official_portal);
        })}>Report to NCCIA</button></>}{portal && <div className="alert">Simulated handoff recorded. <a href={portal} target="_blank" rel="noreferrer">Open official NCCIA portal</a></div>}
      </Panel></> : <Panel title="Evidence review" icon={<FileCheck2 size={20}/>}><p className="empty">Run or select a scan to review its evidence.</p><button onClick={() => void changeTab("Distributed scans")}>Open scans</button></Panel>)}

    {tab === "Audit trail" && <Panel title="Hash-linked records" icon={<Fingerprint size={20}/>}>
      <div className="actions"><button className="primary" disabled={!!busy} onClick={() => void work("Verifying audit chain", async () => {
        setChain(await request("/audit/verify", token).then(r => r.json()));
      })}>Verify audit chain</button>{chain && <strong>{chain.status} · {chain.total_records} of your records</strong>}</div>
      {audit.length ? <div className="table-wrap"><table><thead><tr><th>Time</th><th>Event</th><th>Record hash</th></tr></thead><tbody>{audit.map(event => <tr key={event.id}><td>{new Date(event.created_at).toLocaleString()}</td><td>{event.event_type.replaceAll("_", " ")}</td><td><code title={event.curr_hash}>{event.curr_hash.slice(0, 18)}…</code></td></tr>)}</tbody></table></div> : <p className="empty">Your recorded events appear here.</p>}
    </Panel>}
  </main></div>;
}

createRoot(document.getElementById("root")!).render(<App />);
