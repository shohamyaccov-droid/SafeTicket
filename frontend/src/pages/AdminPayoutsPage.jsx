/* eslint-disable react/prop-types */
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { adminAPI, ensureCsrfToken } from '../services/api';
import { formatAmountForCurrency } from '../utils/priceFormat';
import { toastError, toastSuccess } from '../utils/toast';
import { useBodyScrollLock } from '../hooks/useBodyScrollLock';
import { copyText } from '../utils/clipboard';
import './AdminDashboard.css';

const PAYOUT_TABS = [
  { key: 'due', label: 'לתשלום היום' },
  { key: 'pending', label: 'כל הממתינים' },
  { key: 'transferred', label: 'שולמו' },
];

const BLOCKED_REASON_LABELS = {
  dispute_open: 'מחלוקת פתוחה: לא להעביר',
  order_not_paid: 'ההזמנה לא במצב שולם',
  event_cancelled: 'האירוע בוטל: לא להעביר',
  missing_payout_details: 'למוכר חסרים פרטי בנק/ביט',
  refund_review: 'החזר לקונה ממתין לבדיקה: לא להעביר',
};

function methodLabel(method) {
  return method === 'bit' ? 'ביט' : 'בנק';
}

function errorMessage(err, fallback) {
  const msg = err?.response?.data?.error || err?.response?.data?.detail || err?.message || fallback;
  return typeof msg === 'string' ? msg : fallback;
}

function formatDate(iso) {
  if (!iso) return '';
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return '';
  return d.toLocaleString('he-IL', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
}

function SummaryCard({ label, value, sub, highlight = false }) {
  return (
    <div className={`admin-stat-card${highlight ? ' admin-stat-card--highlight' : ''}`}>
      <div className="admin-stat-label">{label}</div>
      <div className="admin-stat-value admin-stat-value--currency" dir="ltr">
        ₪{value}
      </div>
      {sub ? <div className="admin-stat-sub">{sub}</div> : null}
    </div>
  );
}

function CopyButton({ text, targetRef, label = 'העתק' }) {
  const [copied, setCopied] = useState(false);
  if (!text) return null;
  const onClick = async () => {
    const ok = await copyText(text, targetRef?.current);
    if (ok) {
      setCopied(true);
      toastSuccess('הועתק');
      window.setTimeout(() => setCopied(false), 1500);
    } else {
      toastError('ההעתקה נכשלה. הטקסט סומן, העתיקו ידנית.');
    }
  };
  return (
    <button type="button" className="admin-copy-btn" onClick={onClick} aria-label={`${label}: ${text}`}>
      {copied ? 'הועתק ✓' : label}
    </button>
  );
}

function Destination({ row }) {
  const ref = useRef(null);
  const bank = row.seller_bank || {};
  const method = row.payout_method || bank.payout_method || 'bank';
  if (method === 'bit') {
    const phone = bank.bit_phone_number || '';
    return (
      <div className="admin-bank-cell" dir="rtl">
        <span className="admin-method-badge admin-method-badge--bit">ביט</span>
        <div className="admin-destination-line">
          <span ref={ref} className="admin-td-phone" dir="ltr">
            {phone || '—'}
          </span>
          <CopyButton text={phone} targetRef={ref} />
        </div>
      </div>
    );
  }
  const holder = bank.account_holder_name || '—';
  const copyValue = bank.account_number || '';
  return (
    <div className="admin-bank-cell" dir="rtl">
      <span className="admin-method-badge">בנק</span>
      <div>
        <strong>{holder}</strong>
      </div>
      <div className="admin-bank-meta">
        בנק {bank.bank_name || '—'} · סניף {bank.branch_number || '—'}
      </div>
      <div className="admin-destination-line">
        <span className="admin-bank-meta">חשבון</span>
        <span ref={ref} className="admin-td-phone" dir="ltr">
          {bank.account_number || '—'}
        </span>
        <CopyButton text={copyValue} targetRef={ref} />
      </div>
      {row.payout_destination ? (
        <CopyButton text={row.payout_destination} label="העתק הכל" />
      ) : null}
    </div>
  );
}

function TransferAudit({ row }) {
  return (
    <div className="admin-bank-cell">
      <div>שולם {formatDate(row.transferred_at)}</div>
      <div className="admin-bank-meta">
        {row.transferred_by_username ? `ע״י ${row.transferred_by_username}` : 'ללא רישום מבצע'}
        {row.transfer_method ? ` · ${methodLabel(row.transfer_method)}` : ''}
      </div>
      {row.transfer_reference ? (
        <div className="admin-bank-meta">
          אסמכתא: <span dir="ltr">{row.transfer_reference}</span>
        </div>
      ) : null}
      {row.transfer_note ? <div className="admin-bank-meta">{row.transfer_note}</div> : null}
    </div>
  );
}

function MarkPaidDialog({ row, busy, onCancel, onConfirm }) {
  useBodyScrollLock(true);
  const bank = row.seller_bank || {};
  const defaultMethod = row.payout_method || bank.payout_method || 'bank';
  const [method, setMethod] = useState(defaultMethod);
  const [reference, setReference] = useState('');
  const [note, setNote] = useState('');
  const firstFieldRef = useRef(null);

  useEffect(() => {
    firstFieldRef.current?.focus();
  }, []);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape' && !busy) onCancel();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, onCancel]);

  const amount = formatAmountForCurrency(row.total_seller_payout ?? row.net_payout, 'ILS');
  const destination =
    method === 'bit'
      ? bank.bit_phone_number || '—'
      : [
          bank.account_holder_name,
          bank.bank_name && `בנק ${bank.bank_name}`,
          bank.branch_number && `סניף ${bank.branch_number}`,
          bank.account_number && `חשבון ${bank.account_number}`,
        ]
          .filter(Boolean)
          .join(' · ') || '—';

  const submit = (e) => {
    e.preventDefault();
    if (busy) return;
    onConfirm({
      transfer_method: method,
      transfer_reference: reference.trim(),
      transfer_note: note.trim(),
    });
  };

  return (
    <div
      className="admin-modal-backdrop"
      role="presentation"
      onClick={(e) => {
        if (e.target === e.currentTarget && !busy) onCancel();
      }}
    >
      <form
        className="admin-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="mark-paid-title"
        dir="rtl"
        onSubmit={submit}
      >
        <h2 id="mark-paid-title" className="admin-modal-title">
          אישור העברה למוכר
        </h2>
        <p className="admin-modal-sub">סמנו כשולם רק אחרי שההעברה בוצעה בפועל.</p>
        <dl className="admin-modal-details">
          <div>
            <dt>מוכר</dt>
            <dd>{row.seller_username || '—'}</dd>
          </div>
          <div>
            <dt>סכום להעברה</dt>
            <dd className="admin-modal-amount" dir="ltr">
              ₪{amount}
            </dd>
          </div>
          <div>
            <dt>הזמנה</dt>
            <dd>
              #{row.order_id}
              {row.event_name ? ` · ${row.event_name}` : ''}
            </dd>
          </div>
          <div>
            <dt>יעד</dt>
            <dd className="admin-modal-destination">{destination}</dd>
          </div>
        </dl>
        {row.blocked_reason ? (
          <p className="admin-blocked" role="alert">
            {BLOCKED_REASON_LABELS[row.blocked_reason] || 'התשלום חסום'}
          </p>
        ) : null}
        <label className="admin-modal-field">
          <span>אמצעי העברה</span>
          <select ref={firstFieldRef} value={method} onChange={(e) => setMethod(e.target.value)} disabled={busy}>
            <option value="bank">העברה בנקאית</option>
            <option value="bit">ביט</option>
          </select>
        </label>
        <label className="admin-modal-field">
          <span>אסמכתא (לא חובה)</span>
          <input
            type="text"
            value={reference}
            maxLength={120}
            onChange={(e) => setReference(e.target.value)}
            disabled={busy}
            dir="auto"
            autoComplete="off"
            placeholder="מספר אסמכתא מהבנק או מביט"
          />
        </label>
        <label className="admin-modal-field">
          <span>הערה (לא חובה)</span>
          <textarea
            value={note}
            maxLength={2000}
            rows={2}
            onChange={(e) => setNote(e.target.value)}
            disabled={busy}
            dir="auto"
          />
        </label>
        <div className="admin-modal-actions">
          <button type="submit" className="admin-action-btn admin-action-btn--success" disabled={busy}>
            {busy ? 'מעדכן...' : `העברתי ₪${amount}, סמן כשולם`}
          </button>
          <button type="button" className="admin-action-btn admin-action-btn--ghost" onClick={onCancel} disabled={busy}>
            ביטול
          </button>
        </div>
      </form>
    </div>
  );
}

export default function AdminPayoutsPage() {
  const { user } = useAuth();
  const [tab, setTab] = useState('due');
  const [summary, setSummary] = useState(null);
  const [payouts, setPayouts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [confirmRow, setConfirmRow] = useState(null);
  const [marking, setMarking] = useState(false);
  const [exporting, setExporting] = useState(false);

  const load = useCallback(async (status) => {
    setLoading(true);
    try {
      const res = await adminAPI.getPayouts({ status });
      setSummary(res.data.summary || null);
      setPayouts(res.data.payouts || []);
    } catch (err) {
      toastError(errorMessage(err, 'שגיאה בטעינת תשלומים למוכרים'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load(tab);
  }, [load, tab]);

  const handleConfirm = async (data) => {
    if (!confirmRow) return;
    const payoutId = confirmRow.id;
    setMarking(true);
    try {
      await ensureCsrfToken();
      const res = await adminAPI.markPayoutPaid(payoutId, data);
      toastSuccess('התשלום סומן כשולם');
      if (res.data?.summary) setSummary(res.data.summary);
      setPayouts((prev) => prev.filter((p) => p.id !== payoutId));
      setConfirmRow(null);
    } catch (err) {
      toastError(errorMessage(err, 'לא ניתן לעדכן סטטוס'));
    } finally {
      setMarking(false);
    }
  };

  const handleExport = async () => {
    setExporting(true);
    try {
      const res = await adminAPI.exportPayoutsCsv({ status: tab });
      const blob = res.data instanceof Blob ? res.data : new Blob([res.data], { type: 'text/csv' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `payouts-${tab}-${new Date().toISOString().slice(0, 10)}.csv`;
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    } catch (err) {
      toastError(errorMessage(err, 'הייצוא נכשל'));
    } finally {
      setExporting(false);
    }
  };

  const isTransferredTab = tab === 'transferred';
  const emptyText =
    tab === 'due'
      ? 'אין תשלומים שהגיע זמנם היום'
      : isTransferredTab
        ? 'עדיין אין תשלומים ששולמו'
        : 'אין תשלומים ממתינים כרגע';

  return (
    <div className="admin-dashboard-page">
      <header className="admin-dash-header">
        <div className="admin-dash-header-inner">
          <div>
            <h1 className="admin-dash-title">ניהול תשלומים למוכרים</h1>
            <p className="admin-dash-sub">
              שלום {user?.username || 'מנהל'}. כאן רואים למי להעביר כסף היום ומסמנים העברות שבוצעו.
            </p>
          </div>
          <div className="admin-dash-header-actions">
            <Link to="/admin-panel" className="admin-dash-link-secondary">
              <span aria-hidden="true">→</span> לוח בקרה
            </Link>
            <button type="button" className="admin-dash-refresh" onClick={() => load(tab)} disabled={loading}>
              {loading ? 'טוען...' : 'רענון'}
            </button>
          </div>
        </div>
      </header>

      {summary ? (
        <div className="admin-stats-grid admin-stats-grid--row">
          <SummaryCard
            highlight
            label="לתשלום היום"
            value={formatAmountForCurrency(summary.due_payable_total, 'ILS')}
            sub={`${summary.due_payable_count ?? 0} העברות מוכנות${
              summary.due_blocked_count ? ` · ${summary.due_blocked_count} חסומות` : ''
            }`}
          />
          <SummaryCard
            label="סה״כ ממתין לתשלום למוכרים"
            value={formatAmountForCurrency(summary.total_pending_owed, 'ILS')}
            sub={`${summary.pending_count ?? 0} תשלומים ממתינים`}
          />
          <SummaryCard
            label="הכנסות פלטפורמה"
            value={formatAmountForCurrency(summary.total_platform_revenue, 'ILS')}
            sub="סה״כ עמלות שנגבו"
          />
        </div>
      ) : null}

      <section className="admin-section">
        <div className="admin-payout-toolbar">
          <div className="admin-tabs" role="tablist" aria-label="סינון תשלומים">
            {PAYOUT_TABS.map((t) => (
              <button
                key={t.key}
                type="button"
                role="tab"
                aria-selected={tab === t.key}
                className={`admin-tab${tab === t.key ? ' admin-tab--active' : ''}`}
                onClick={() => setTab(t.key)}
              >
                {t.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className="admin-action-btn admin-action-btn--ghost"
            onClick={handleExport}
            disabled={exporting || loading || payouts.length === 0}
          >
            {exporting ? 'מייצא...' : 'ייצוא לאקסל'}
          </button>
        </div>
        <div className="admin-table-wrap">
          <table className="admin-transactions-table">
            <thead>
              <tr>
                <th>מוכר</th>
                <th>לאן להעביר</th>
                <th>אירוע / הזמנה</th>
                <th>סכום נטו למוכר</th>
                <th>עמלה</th>
                <th>{isTransferredTab ? 'פרטי העברה' : 'פעולה'}</th>
              </tr>
            </thead>
            <tbody>
              {loading ? (
                <tr>
                  <td colSpan={6} className="admin-empty-cell">
                    טוען...
                  </td>
                </tr>
              ) : payouts.length === 0 ? (
                <tr>
                  <td colSpan={6} className="admin-empty-cell">
                    {emptyText}
                  </td>
                </tr>
              ) : (
                payouts.map((row) => (
                  <tr key={row.id} className={row.blocked_reason ? 'admin-row--blocked' : undefined}>
                    <td data-label="מוכר">
                      <div>{row.seller_username || '—'}</div>
                      <div className="admin-muted">{row.seller_email || ''}</div>
                    </td>
                    <td data-label="לאן">
                      <Destination row={row} />
                    </td>
                    <td data-label="אירוע">
                      <div>{row.event_name || `הזמנה #${row.order_id}`}</div>
                      <div className="admin-muted">
                        #{row.order_id}
                        {row.payout_eligible_date ? ` · זכאי מ־${formatDate(row.payout_eligible_date)}` : ''}
                      </div>
                    </td>
                    <td data-label="נטו" dir="ltr">
                      ₪{formatAmountForCurrency(row.total_seller_payout ?? row.net_payout, 'ILS')}
                      {Number(row.seller_bonus_amount || 0) > 0 && (
                        <div className="admin-muted">
                          כולל בונוס ₪{formatAmountForCurrency(row.seller_bonus_amount, 'ILS')}
                        </div>
                      )}
                    </td>
                    <td data-label="עמלה" dir="ltr">
                      ₪{formatAmountForCurrency(row.platform_fee, 'ILS')}
                      {row.platform_fee_percent != null ? ` (${row.platform_fee_percent}%)` : ''}
                    </td>
                    <td data-label={isTransferredTab ? 'העברה' : 'פעולה'}>
                      {isTransferredTab || row.payout_status === 'transferred' ? (
                        <TransferAudit row={row} />
                      ) : (
                        <div className="admin-action-cell">
                          {row.blocked_reason ? (
                            <span className="admin-blocked">
                              {BLOCKED_REASON_LABELS[row.blocked_reason] || 'חסום'}
                            </span>
                          ) : null}
                          <button
                            type="button"
                            className="admin-action-btn admin-action-btn--success"
                            disabled={Boolean(row.blocked_reason) || marking}
                            onClick={() => setConfirmRow(row)}
                          >
                            סמן כשולם
                          </button>
                        </div>
                      )}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>

      {confirmRow ? (
        <MarkPaidDialog
          row={confirmRow}
          busy={marking}
          onCancel={() => setConfirmRow(null)}
          onConfirm={handleConfirm}
        />
      ) : null}
    </div>
  );
}
