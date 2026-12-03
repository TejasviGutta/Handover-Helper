import { useEffect, useRef, useState } from "react";
// Pull in page-switching tools, the same ones the Dashboard uses.
import { Link, useNavigate } from "react-router-dom";

// Pull in the ready-made drag-and-drop tool we installed.
import { useDropzone } from "react-dropzone";
import { supabase } from "../lib/supabaseClient.js";
import { handoverApi } from "../lib/handoverApi.js";
import { useRole } from "../lib/useRole.js";
import { canAccessAdmin } from "../lib/roles.js";

import { HandoverHeading, HandoverNavbar, StepTracker, workflowCard, workflowMain, workflowPrimary, workflowSecondary } from "../components/HandoverPageChrome.jsx";

const API_URL = import.meta.env.VITE_API_URL ?? "http://127.0.0.1:8000";

const MAX_FILE_SIZE = 20 * 1024 * 1024;

const ACCEPTED_TYPES = {
  "application/pdf": [".pdf"],
  "application/vnd.openxmlformats-officedocument.wordprocessingml.document": [".docx"],
  "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": [".xlsx"],
  "text/csv": [".csv"],
  "text/plain": [".txt"],
};

const STATUS_STYLES = {
  uploading: {
    label: "Uploading",
    className: "bg-gray-100 text-gray-700",
  },
  uploaded: {
    label: "Uploaded",
    className: "bg-gray-100 text-gray-700",
  },
  processing: {
    label: "Processing",
    className: "bg-blue-50 text-blue-700",
  },
  done: {
    label: "Ready",
    className: "bg-green-50 text-green-700",
  },
  index_failed: {
    label: "Not indexed",
    className: "bg-amber-50 text-amber-800",
  },
  failed: {
    label: "Failed",
    className: "bg-red-50 text-red-700",
  },
};

function rejectionMessage(rejection) {
  const codes = rejection.errors.map((error) => error.code);

  if (codes.includes("file-invalid-type")) {
    return "File type not supported";
  }

  if (codes.includes("file-too-large")) {
    return "File is too large (20 MB max)";
  }

  return "This file can't be added";
}

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) {
    return `${Math.round(bytes / 1024)} KB`;
  }
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function fileTypeLabel(name) {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";

  const labels = {
    pdf: "PDF",
    docx: "Word",
    xlsx: "Excel",
    csv: "CSV",
    txt: "Text",
  };

  return labels[ext] ?? (ext ? ext.toUpperCase() : "Unknown");
}

function DocIcon({ className }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
      <path d="M14 3v5h5" />
    </svg>
  );
}

function UploadIcon({ className }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <path d="M12 16V4" />
      <path d="M7 9l5-5 5 5" />
      <path d="M5 20h14" />
    </svg>
  );
}

function ArrowIcon({ className }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
    >
      <path d="M5 12h14" />
      <path d="M13 6l6 6-6 6" />
    </svg>
  );
}

// The page itself.
export default function UploadPage() {
  const navigate = useNavigate();
  const { role, isDeparting } = useRole();
  const showAdmin = canAccessAdmin(role, isDeparting);

  const [email, setEmail] = useState("");
  const [projectId, setProjectId] = useState("");
  const [projects, setProjects] = useState([]);
  const [projectStatus, setProjectStatus] = useState("Loading handovers…");
  const [files, setFiles] = useState([]);
  const [blocked, setBlocked] = useState([]);

  const uploadsRef = useRef(new Map());

  useEffect(() => {
    const controller = new AbortController();
    supabase.auth.getUser().then(({ data }) => {
      setEmail(data.user?.email ?? "");
    });
    handoverApi("/handovers", { signal: controller.signal }).then((items) => {
      if (controller.signal.aborted) return;
      const editable = items.filter((item) => item.can_edit);
      setProjects(editable);
      if (editable.length === 1) setProjectId(editable[0].id);
      setProjectStatus(editable.length ? "" : "No handovers available for upload.");
    }).catch(() => {
      if (!controller.signal.aborted) setProjectStatus("Could not load handovers. Refresh to retry.");
    });
    return () => controller.abort();
  }, []);

  async function handleSignOut() {
    await supabase.auth.signOut();
    navigate("/");
  }

  function updateFile(id, changes) {
    setFiles((current) =>
      current.map((item) =>
        item.id === id ? { ...item, ...changes } : item
      )
    );
  }

  async function startUpload(item) {
    const { data } = await supabase.auth.getSession();
    const token = data.session?.access_token;

    if (!token) {
      updateFile(item.id, {
        status: "failed",
        error: "Please sign in to upload files.",
      });
      return;
    }

    const formData = new FormData();
    formData.append("file", item.file);
    formData.append("handover_id", projectId);

    const xhr = new XMLHttpRequest();
    uploadsRef.current.set(item.id, xhr);

    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) {
        updateFile(item.id, {
          progress: Math.round(
            (event.loaded / event.total) * 100
          ),
        });
      }
    };

    xhr.upload.onload = () => {
      updateFile(item.id, {
        progress: 100,
        status: "processing",
      });
    };

    xhr.onload = () => {
      uploadsRef.current.delete(item.id);

      let body = null;

      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        body = null;
      }

      if (xhr.status === 201) {
        const indexed = body?.indexing_status === "indexed";
        const documentId = body?.document?.id;

        updateFile(item.id, {
          progress: 100,
          status:
            indexed && documentId
              ? "done"
              : "index_failed",
          documentId,
          indexingStatus: body?.indexing_status,
          contactsMessage: body?.contacts_status === "saved"
            ? `${body.contacts_added ?? 0} new contacts added to the handover.`
            : body?.contacts_status === "failed"
              ? "Document saved, but contacts could not be extracted. Re-upload to retry."
              : null,
          error:
            indexed && documentId
              ? null
              : "Document saved, but AI indexing is not ready. Learn is unavailable.",
        });
      } else {
        updateFile(item.id, {
          status: "failed",
          error:
            typeof body?.detail === "string"
              ? body.detail
              : "Upload failed. Please try again.",
        });
      }
    };

    xhr.onerror = () => {
      uploadsRef.current.delete(item.id);

      updateFile(item.id, {
        status: "failed",
        error:
          "Couldn't reach the server. Check your connection and try again.",
      });
    };

    xhr.open("POST", `${API_URL}/files/upload`);
    xhr.setRequestHeader(
      "Authorization",
      `Bearer ${token}`
    );
    xhr.send(formData);
  }

  function onDrop(acceptedFiles, rejectedFiles) {
    if (!projectId) return;
    const goodItems = acceptedFiles.map((file) => ({
      id: crypto.randomUUID(),
      file,
      progress: 0,
      status: "uploading",
    }));

    setFiles((current) => [...current, ...goodItems]);

    goodItems.forEach((item) => startUpload(item));

    setBlocked(
      rejectedFiles.map((rejection) => ({
        id: crypto.randomUUID(),
        name: rejection.file.name,
        message: rejectionMessage(rejection),
      }))
    );
  }

  async function removeFile(id) {
    const item = files.find((entry) => entry.id === id);

    // Still uploading, or the upload failed: nothing is stored yet, so just cancel.
    if (!item?.documentId) {
      const xhr = uploadsRef.current.get(id);
      if (xhr) {
        xhr.abort();
        uploadsRef.current.delete(id);
      }
      setFiles((current) => current.filter((entry) => entry.id !== id));
      return;
    }

    if (
      !window.confirm(
        `Delete "${item.file.name}"? This permanently removes the file and its AI index.`
      )
    ) {
      return;
    }

    updateFile(id, { deleting: true, error: null });

    try {
      const { data } = await supabase.auth.getSession();
      const token = data.session?.access_token;
      if (!token) throw new Error("Please sign in to delete files.");

      const response = await fetch(`${API_URL}/files/${item.documentId}`, {
        method: "DELETE",
        headers: { Authorization: `Bearer ${token}` },
      });

      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : "Could not delete the file. Please try again."
        );
      }

      setFiles((current) => current.filter((entry) => entry.id !== id));
    } catch (error) {
      updateFile(id, { deleting: false, error: error.message });
    }
  }

  const {
    getRootProps,
    getInputProps,
    isDragActive,
  } = useDropzone({
    onDrop,
    accept: ACCEPTED_TYPES,
    maxSize: MAX_FILE_SIZE,
    disabled: !projectId,
  });

  return (
    <div className="dash-shell admin-shell upload-page">
      <HandoverNavbar showAdmin={showAdmin} email={email} onSignOut={handleSignOut} />

      <main className={`upload-main ${workflowMain}`}>
        <HandoverHeading title="Gather your work">Upload the files your replacement will need.</HandoverHeading>

        <div className="mt-6">
          <StepTracker currentStep={1} />
        </div>

        <div className="upload-workspace mt-4">
          <section className={`upload-card ${workflowCard}`}>
            <div>
              <label
                htmlFor="project"
                className="block text-sm font-medium text-gray-900"
              >
                Project
              </label>

              <select
                id="project"
                value={projectId}
                disabled={files.length > 0 || !projects.length}
                onChange={(e) =>
                  setProjectId(e.target.value)
                }
                className="workflow-field mt-2 w-full"
              >
                <option value="" disabled>
                  Select a project
                </option>

                {projects.map((project) => (
                  <option
                    key={project.id}
                    value={project.id}
                  >
                    {project.project_name}
                  </option>
                ))}
              </select>
              {projectStatus && <p role="status">{projectStatus}</p>}
            </div>

            <div
              {...getRootProps()}
              aria-disabled={!projectId}
              className={`mt-4 rounded-xl border-2 border-dashed px-4 py-3 text-center transition ${
                !projectId
                  ? "cursor-not-allowed border-gray-300 bg-gray-100"
                  : isDragActive
                  ? "border-brand-red bg-red-50"
                  : "cursor-pointer border-gray-300 bg-gray-50 hover:border-red-300"
              }`}
            >
              <input {...getInputProps()} />

              <div className="mx-auto flex h-8 w-8 items-center justify-center rounded-lg bg-red-50 text-brand-red">
                <UploadIcon className="h-5 w-5" />
              </div>

              <p className="mt-2 text-sm font-medium text-gray-900">
                {!projectId
                  ? "Select a project above to upload files."
                  : isDragActive
                  ? "Drop your files here"
                  : "Hand off your work. Drop files here or click to browse."}
              </p>

              <p className="mt-1 text-xs text-gray-500">
                PDF, Word (.docx), Excel (.xlsx), CSV,
                or text (.txt). 20 MB max per file.
              </p>
            </div>

            {(blocked.length > 0 || files.length > 0) && (
              <div className="upload-results mt-4" tabIndex={0} role="region" aria-label="Upload results">
                {blocked.length > 0 && (
                  <div
                    role="alert"
                    className="rounded-lg border border-red-200 bg-red-50 px-4 py-3"
                  >
                    <p className="text-sm font-medium text-red-800">
                      Some files weren't added:
                    </p>

                    <ul className="mt-1 space-y-1">
                      {blocked.map((item) => (
                        <li
                          key={item.id}
                          className="text-sm text-red-700"
                        >
                          {item.name}: {item.message}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {files.length > 0 && (
                  <div className={blocked.length > 0 ? "mt-3" : undefined}>
                    <h2 className="flex items-center gap-2 text-sm font-medium text-gray-900">
                      Files

                      <span className="rounded-full bg-red-50 px-2 py-0.5 text-xs text-brand-red">
                        {files.length}
                      </span>
                    </h2>

                    <ul className="mt-3 divide-y divide-gray-200 rounded-xl border border-gray-200">
                      {files.map((item) => (
                        <li
                          key={item.id}
                          className="flex flex-col gap-3 px-4 py-3 sm:flex-row sm:items-center sm:gap-4"
                        >
                          <div className="flex min-w-0 flex-1 items-center gap-3">
                            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-red-50 text-brand-red">
                              <DocIcon className="h-5 w-5" />
                            </div>

                            <div className="min-w-0">
                              <p className="truncate font-medium text-gray-900">
                                {item.file.name}
                              </p>

                              <p className="text-sm text-gray-500">
                                {formatSize(item.file.size)} ·{" "}
                                {fileTypeLabel(item.file.name)}
                              </p>

                              {item.contactsMessage && <p className="mt-1 text-sm text-gray-600">{item.contactsMessage}</p>}
                              {item.error && (
                                <p className="mt-1 text-sm text-red-600">
                                  {item.error}
                                </p>
                              )}
                            </div>
                          </div>

                          <div className="flex items-center gap-3 sm:gap-4">
                            <div className="min-w-0 flex-1 sm:w-32 sm:flex-none">
                              <p className="text-right text-xs text-gray-500">
                                {item.progress}%
                              </p>

                              <div className="mt-1 h-1.5 w-full overflow-hidden rounded-full bg-gray-200">
                                <div
                                  className={`h-full rounded-full transition-all duration-300 ${
                                    item.status === "failed"
                                      ? "bg-red-500"
                                      : item.status === "index_failed"
                                        ? "bg-amber-500"
                                        : "bg-brand-red"
                                  }`}
                                  style={{
                                    width: `${item.progress}%`,
                                  }}
                                />
                              </div>
                            </div>

                            <span
                              className={`w-24 shrink-0 rounded-full px-2.5 py-1 text-center text-xs font-medium ${
                                STATUS_STYLES[item.status].className
                              }`}
                            >
                              {STATUS_STYLES[item.status].label}
                            </span>

                            <button
                              type="button"
                              disabled={item.deleting}
                              onClick={() => removeFile(item.id)}
                              className={`shrink-0 ${workflowSecondary}`}
                            >
                              {item.deleting ? "Deleting..." : item.documentId ? "Delete" : "Remove"}
                            </button>
                          </div>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}

            <div className="mt-4 flex justify-end border-t border-gray-200 pt-3">
              <Link
                to="/learn"
                className={workflowPrimary}
              >
                Learn
                <ArrowIcon className="h-4 w-4" />
              </Link>
            </div>
          </section>
        </div>
      </main>
    </div>
  );
}
