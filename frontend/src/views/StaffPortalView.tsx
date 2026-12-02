import { useEffect, useState } from "react";

import {
  ApiError,
  api,
  type PortalStatusResponse,
  type PortalTicketReceipt,
} from "../api";
import { useUi } from "../i18n";

export function StaffPortalView({ onBackToAdmin }: { onBackToAdmin: () => void }) {
  const { lang, theme, toggleLang, toggleTheme, t } = useUi();
  const isAr = lang === "ar";
  const [statusData, setStatusData] = useState<PortalStatusResponse | null>(null);
  const [title, setTitle] = useState("");
  const [department, setDepartment] = useState("Reception");
  const [priority, setPriority] = useState<"low" | "normal" | "high" | "critical">("normal");
  const [requester, setRequester] = useState("");
  const [room, setRoom] = useState("");
  const [ext, setExt] = useState("");
  const [description, setDescription] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [receipt, setReceipt] = useState<PortalTicketReceipt | null>(null);
  const [trackCode, setTrackCode] = useState("");
  const [tracked, setTracked] = useState<PortalTicketReceipt | null>(null);
  const [notice, setNotice] = useState("");

  useEffect(() => {
    api
      .portalStatus()
      .then(setStatusData)
      .catch(() => undefined);
  }, []);

  async function submitTicket(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitting(true);
    setNotice("");
    try {
      const res = await api.portalSubmitTicket({
        title: title.trim(),
        description: description.trim() || undefined,
        department,
        priority,
        requester_name: requester.trim(),
        room_location: room.trim() || undefined,
        contact_ext: ext.trim() || undefined,
      });
      setReceipt(res);
      setTrackCode(res.tracking_code);
      setTitle("");
      setDescription("");
      setNotice(
        isAr
          ? `تم إرسال البلاغ بنجاح! رقم المتابعة: ${res.tracking_code}`
          : `Ticket submitted! Save your tracking code: ${res.tracking_code}`,
      );
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : "Failed to submit ticket");
    } finally {
      setSubmitting(false);
    }
  }

  async function lookupTicket(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setNotice("");
    setTracked(null);
    try {
      const res = await api.portalTrackTicket(trackCode.trim());
      setTracked(res);
    } catch (error) {
      setNotice(error instanceof ApiError ? error.message : "Tracking code not found");
    }
  }

  return (
    <div className="app is-guest">
      <header className="topbar">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            <i />
            <i />
            <i />
            <i />
          </span>
          <span className="brand-name">AD-NMS</span>
        </div>
        <span className="brand-sub">
          {isAr ? "بوابة الدعم الفني للموظفين" : "Hospital Staff IT Self-Service Portal"}
        </span>
        <div className="topbar-right">
          <button type="button" className="btn ghost tiny" onClick={toggleLang}>
            {t("topbar.lang_toggle")}
          </button>
          <button type="button" className="btn ghost tiny" onClick={toggleTheme}>
            {theme === "dark" ? t("topbar.light") : t("topbar.dark")}
          </button>
          <button type="button" className="btn tiny" onClick={onBackToAdmin}>
            {isAr ? "دخول مسؤولي IT" : "IT Admin Sign-In"}
          </button>
        </div>
      </header>

      <main className="content" style={{ maxWidth: 960, margin: "0 auto", padding: "24px 16px" }}>
        <div style={{ marginBottom: 20 }}>
          <p className="eyebrow">
            {statusData?.hospital_name ?? (isAr ? "خدمات تقنية المعلومات" : "Hospital IT Services")}
          </p>
          <h1>{isAr ? "بوابة الدعم الفني السريع" : "IT Support Self-Service Portal"}</h1>
          <p className="muted">
            {isAr
              ? "أرسل بلاغاً فنياً مباشرة لفريق تقنية المعلومات أو تابع حالة بلاغك برقم المتابعة دون الحاجة لتسجيل الدخول."
              : "Report an IT issue directly to the hospital helpdesk or check your ticket status — no admin login required."}
          </p>
        </div>

        {/* Service status cards */}
        <section className="panel" style={{ marginBottom: 16 }}>
          <div className="panel-head">
            <h2>{isAr ? "حالة خدمات المستشفى الآن" : "Live Hospital IT Service Status"}</h2>
          </div>
          <div
            style={{
              display: "grid",
              gridTemplateColumns: "repeat(auto-fit, minmax(200px, 1fr))",
              gap: 10,
            }}
          >
            {(statusData?.services ?? []).map((svc) => (
              <div
                key={svc.name}
                style={{
                  border: "1px solid var(--border)",
                  borderRadius: 8,
                  padding: 12,
                  background: "var(--surface)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong style={{ fontSize: 13 }}>{svc.name}</strong>
                  <span
                    className={`chip ${svc.status === "operational" ? "ok" : "warn"}`}
                    style={{ fontSize: 11 }}
                  >
                    {svc.status === "operational"
                      ? isAr
                        ? "يعمل"
                        : "Operational"
                      : isAr
                        ? "صيانة"
                        : "Degraded"}
                  </span>
                </div>
                <p className="muted" style={{ fontSize: 12, margin: "6px 0 0" }}>
                  {svc.detail}
                </p>
              </div>
            ))}
          </div>
        </section>

        <div
          style={{
            display: "grid",
            gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))",
            gap: 16,
          }}
        >
          {/* Submit ticket form */}
          <section className="panel">
            <div className="panel-head">
              <h2>{isAr ? "إرسال بلاغ فني جديد" : "Submit a Support Request"}</h2>
            </div>
            <form onSubmit={(e) => void submitTicket(e)} style={{ display: "grid", gap: 10 }}>
              <label className="field">
                <span>{isAr ? "اسم الموظف / الطبيب" : "Your Name"}</span>
                <input
                  required
                  minLength={2}
                  value={requester}
                  onChange={(e) => setRequester(e.target.value)}
                  placeholder={isAr ? "مثال: د. أحمد علي" : "e.g. Dr. Sara Hassan"}
                />
              </label>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                <label className="field">
                  <span>{isAr ? "القسم" : "Department"}</span>
                  <select value={department} onChange={(e) => setDepartment(e.target.value)}>
                    <option value="Reception">Reception</option>
                    <option value="ER">ER / Emergency</option>
                    <option value="ICU">ICU</option>
                    <option value="Lab">Lab</option>
                    <option value="Radiology">Radiology</option>
                    <option value="Pharmacy">Pharmacy</option>
                    <option value="Accounting">Accounting</option>
                    <option value="Clinic">Outpatient Clinic</option>
                    <option value="General">General</option>
                  </select>
                </label>
                <label className="field">
                  <span>{isAr ? "الأولوية" : "Priority"}</span>
                  <select
                    value={priority}
                    onChange={(e) =>
                      setPriority(e.target.value as "low" | "normal" | "high" | "critical")
                    }
                  >
                    <option value="low">{isAr ? "منخفضة" : "Low"}</option>
                    <option value="normal">{isAr ? "عادية" : "Normal"}</option>
                    <option value="high">{isAr ? "عاجلة" : "High"}</option>
                    <option value="critical">{isAr ? "حرجة (توقف عمل)" : "Critical"}</option>
                  </select>
                </label>
              </div>
              <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8 }}>
                <label className="field">
                  <span>{isAr ? "رقم الغرفة / المكتب" : "Room / Desk"}</span>
                  <input
                    value={room}
                    onChange={(e) => setRoom(e.target.value)}
                    placeholder="e.g. Clinic 204"
                  />
                </label>
                <label className="field">
                  <span>{isAr ? "التحويلة / الهاتف" : "Extension / Phone"}</span>
                  <input
                    value={ext}
                    onChange={(e) => setExt(e.target.value)}
                    placeholder="e.g. Ext 112"
                  />
                </label>
              </div>
              <label className="field">
                <span>{isAr ? "عنوان المشكلة" : "Issue Summary"}</span>
                <input
                  required
                  minLength={3}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder={
                    isAr ? "مثال: الطابعة لا تطبع الوصفات" : "e.g. Printer not printing prescriptions"
                  }
                />
              </label>
              <label className="field">
                <span>{isAr ? "تفاصيل إضافية (اختياري)" : "Details (optional)"}</span>
                <textarea
                  rows={3}
                  value={description}
                  onChange={(e) => setDescription(e.target.value)}
                  placeholder={isAr ? "أي رسالة خطأ أو اسم الجهاز..." : "Error message or PC name..."}
                />
              </label>
              <button type="submit" className="btn primary" disabled={submitting}>
                {submitting
                  ? isAr
                    ? "جاري الإرسال..."
                    : "Submitting..."
                  : isAr
                    ? "إرسال البلاغ"
                    : "Submit IT Ticket"}
              </button>
            </form>

            {receipt && (
              <div
                style={{
                  marginTop: 12,
                  padding: 12,
                  borderRadius: 8,
                  border: "1px solid var(--ok, #22c55e)",
                  background: "var(--surface)",
                }}
              >
                <strong>
                  {isAr ? "رقم المتابعة الخاص بك:" : "Your Tracking Code:"}{" "}
                  <code>{receipt.tracking_code}</code>
                </strong>
                <p className="muted" style={{ fontSize: 12, margin: "4px 0 0" }}>
                  {receipt.title} · {receipt.department} · {receipt.status}
                </p>
              </div>
            )}
          </section>

          {/* Track ticket status */}
          <section className="panel">
            <div className="panel-head">
              <h2>{isAr ? "متابعة حالة البلاغ" : "Track My Ticket"}</h2>
            </div>
            <form onSubmit={(e) => void lookupTicket(e)} style={{ display: "flex", gap: 8 }}>
              <input
                required
                value={trackCode}
                onChange={(e) => setTrackCode(e.target.value)}
                placeholder="TKT-XXXXXX"
                style={{ flex: 1 }}
              />
              <button type="submit" className="btn">
                {isAr ? "بحث" : "Check"}
              </button>
            </form>

            {tracked && (
              <div
                style={{
                  marginTop: 14,
                  padding: 12,
                  borderRadius: 8,
                  border: "1px solid var(--border)",
                  background: "var(--surface)",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
                  <strong>{tracked.tracking_code}</strong>
                  <span className="chip">{tracked.status}</span>
                </div>
                <p style={{ margin: "6px 0 4px", fontWeight: 600 }}>{tracked.title}</p>
                <p className="muted" style={{ fontSize: 12, margin: 0 }}>
                  {isAr ? "القسم:" : "Dept:"} {tracked.department} ·{" "}
                  {isAr ? "مقدم الطلب:" : "Requester:"} {tracked.requester_name}
                </p>
                <p className="muted" style={{ fontSize: 12, margin: "4px 0 0" }}>
                  {isAr ? "الفني المسؤول:" : "Assigned IT:"} {tracked.assigned_to ?? "Queue"}
                </p>
              </div>
            )}

            {notice && (
              <p role="status" className="status" style={{ marginTop: 12 }}>
                {notice}
              </p>
            )}
          </section>
        </div>
      </main>
    </div>
  );
}
