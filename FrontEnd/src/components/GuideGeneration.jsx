import { useEffect, useState } from "react";
import { handoverApi as api } from "../lib/handoverApi.js";
import { workflowPrimary, workflowSecondary } from "./HandoverPageChrome.jsx";

async function downloadPdf(path) {
  const response = await api(path, { download: true });
  if (!response.headers.get("content-type")?.includes("application/pdf")) {
    throw new Error("The guide PDF is unavailable. Try again.");
  }
  const url = URL.createObjectURL(await response.blob());
  const link = document.createElement("a");
  link.href = url;
  link.download = response.headers.get("content-disposition")?.match(/filename="([^"]+)"/)?.[1]
    ?? "Handover_Guide.pdf";
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export default function GuideGeneration({ base, canGenerate, approved, onLoadContent }) {
  const [job, setJob] = useState(null);
  const [checking, setChecking] = useState(canGenerate);
  const [error, setError] = useState("");
  const [action, setAction] = useState(null);
  const route = base + "/guide-generation";
  const running = job?.state === "running";
  const starting = action === "generate";
  const jobId = job?.id;

  useEffect(() => {
    if (!canGenerate) return undefined;
    const controller = new AbortController();
    api(route, { signal: controller.signal })
      .then((current) => { if (!controller.signal.aborted) setJob(current); })
      .catch((failure) => { if (!controller.signal.aborted) setError(failure.message); })
      .finally(() => { if (!controller.signal.aborted) setChecking(false); });
    return () => controller.abort();
  }, [canGenerate, route]);

  useEffect(() => {
    if (!canGenerate || !running) return undefined;
    const controller = new AbortController();
    let timer;
    let delay = 1000;

    async function poll() {
      try {
        const current = await api(route, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setJob(current);
        setError(current ? "" : "The guide job expired or the server restarted. Generate it again.");
        if (current?.state !== "running") return;
        delay = 1000;
      } catch (failure) {
        if (controller.signal.aborted) return;
        setError(`Could not check progress. Retrying. ${failure.message}`);
        delay = 2500;
      }
      timer = setTimeout(poll, delay);
    }

    timer = setTimeout(poll, delay);
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [canGenerate, jobId, route, running]);

  async function perform(next, operation) {
    setAction(next);
    setError("");
    try {
      await operation();
    } catch (failure) {
      setError(failure.message);
    } finally {
      setAction(null);
    }
  }

  function start() {
    if (job?.state === "ready" && !window.confirm("Replace the generated PDF with a new draft?")) return;
    perform("generate", async () => {
      setJob(await api(route, {
        method: "POST", body: { replace_job_id: jobId ?? null },
      }));
    });
  }

  function transfer() {
    perform("transfer", async () => {
      const { content } = await api(`${route}/${jobId}/content`);
      if (window.confirm("Replace the editor text with this AI draft? Save the draft when you are ready.")) {
        onLoadContent(content);
      }
    });
  }

  if (!canGenerate && !approved) return null;

  return (
    <div className="workflow-guide-tools">
      <div className="workflow-actions">
        {canGenerate && (
          <button type="button" className={job?.state === "ready" ? workflowSecondary : workflowPrimary}
            disabled={checking || running || Boolean(action)} onClick={start}>
            {job?.state === "ready" ? "Regenerate AI guide" : job?.state === "failed"
              ? "Retry generation" : "Generate AI Handover Guide"}
          </button>
        )}
        {approved && (
          <button type="button" className={workflowSecondary} disabled={Boolean(action)}
            onClick={() => perform("approved", () => downloadPdf(base + "/guide/approved.pdf"))}>
            {action === "approved" ? "Preparing PDF…" : "Download approved guide"}
          </button>
        )}
      </div>
      {canGenerate && (running || starting) && (
        <div className="workflow-guide-progress">
          <div role="status">
            <span className="workflow-guide-spinner" aria-hidden="true" />
            {starting ? "Starting generation" : job.stage} · {starting ? 0 : job.percent}%
          </div>
          <progress aria-label="Guide generation progress" max="100" value={starting ? 0 : job.percent} />
        </div>
      )}
      {canGenerate && job?.state === "ready" && !starting && (
        <>
          <p role="status"><strong>AI-generated draft ready · 100%</strong><br />{job.filename}</p>
          <div className="workflow-actions">
            <button type="button" className={workflowPrimary} disabled={Boolean(action)}
              onClick={() => perform("download", () => downloadPdf(`${route}/${jobId}/pdf`))}>
              {action === "download" ? "Downloading…" : "Download Handover Guide"}
            </button>
            {onLoadContent && (
              <button type="button" className={workflowSecondary} disabled={Boolean(action)} onClick={transfer}>
                {action === "transfer" ? "Loading draft…" : "Use draft in editor"}
              </button>
            )}
          </div>
        </>
      )}
      {(error || (job?.state === "failed" && !starting)) && <p role="alert">{error || job.error}</p>}
    </div>
  );
}
