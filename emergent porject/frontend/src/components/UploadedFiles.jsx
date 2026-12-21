import { useCallback, useEffect, useState } from "react";
import { Download, FileText } from "lucide-react";
import { api, getErrorDetail } from "@/lib/api";
import { formatDateTime } from "@/lib/formatters";

function formatSize(bytes) {
  if (!Number.isFinite(bytes) || bytes <= 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function UploadedFiles({ refreshKey = 0, onUnauthorized }) {
  const [uploads, setUploads] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [downloading, setDownloading] = useState("");

  const load = useCallback(() => {
    setLoading(true);
    setError("");
    api
      .uploadHistory()
      .then((response) => setUploads(response.data))
      .catch((err) => {
        if (err?.response?.status === 401 && onUnauthorized) {
          onUnauthorized();
          return;
        }
        setError(getErrorDetail(err, "Unable to load uploaded-file history."));
      })
      .finally(() => setLoading(false));
  }, [onUnauthorized]);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  const download = async (upload) => {
    setDownloading(upload.id);
    setError("");
    try {
      const response = await api.downloadUpload(upload.id);
      const url = window.URL.createObjectURL(response.data);
      const link = document.createElement("a");
      link.href = url;
      link.download = upload.filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.setTimeout(() => window.URL.revokeObjectURL(url), 1000);
    } catch (err) {
      if (err?.response?.status === 401 && onUnauthorized) {
        onUnauthorized();
        return;
      }
      setError(getErrorDetail(err, `Unable to download ${upload.filename}.`));
    } finally {
      setDownloading("");
    }
  };

  return (
    <section className="panel table-panel" data-testid="uploaded-files-panel">
      <div className="panel-head">
        <div>
          <span className="section-kicker">FILE UPLOAD HISTORY</span>
          <h3>Uploaded statements &amp; transaction files</h3>
        </div>
      </div>
      {error && <div className="error" role="alert">{error}</div>}
      {loading ? (
        <div className="empty" data-testid="uploads-loading">Loading uploaded files…</div>
      ) : uploads.length ? (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>File</th>
                <th>Type</th>
                <th>Uploaded</th>
                <th>Transactions imported</th>
                <th>Size</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {uploads.map((upload) => (
                <tr key={upload.id} data-testid={`uploaded-file-${upload.id}`}>
                  <td><strong className="mono"><FileText size={14} /> {upload.filename}</strong></td>
                  <td>{upload.content_type === "application/pdf" ? "PDF" : "CSV"}</td>
                  <td>{formatDateTime(upload.uploaded_at)}</td>
                  <td className="mono">{Number(upload.transactions_imported || 0).toLocaleString()}</td>
                  <td className="mono">{formatSize(Number(upload.size_bytes))}</td>
                  <td>
                    {upload.download_available && (
                      <button
                        type="button"
                        className="text-btn"
                        data-testid={`download-upload-${upload.id}`}
                        onClick={() => download(upload)}
                        disabled={downloading === upload.id}
                      >
                        <Download size={14} />
                        {downloading === upload.id ? "Downloading…" : "Download"}
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div className="empty" data-testid="uploaded-files-empty">
          No CSV or PDF files have been uploaded for this account yet.
        </div>
      )}
    </section>
  );
}
