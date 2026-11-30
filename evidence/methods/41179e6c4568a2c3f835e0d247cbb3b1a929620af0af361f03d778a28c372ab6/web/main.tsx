import { useEffect, useRef, useState } from 'react';
import type { FormEvent, ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { request } from './api';
import type {
  CaptureSpec,
  Fault,
  Job,
  PairedRow,
  Point,
  Report,
  RowPage,
  Source,
  Specification,
  Target,
} from './types';
import './style.css';

const targetNames: Record<Target, string> = {
  imported_baseline: 'Imported baseline',
  before_bulk_delete: 'Before bulk deletion',
  after_bulk_delete: 'After bulk deletion',
};
const states: Record<string, string> = {
  queued: 'Queued',
  running: 'Running',
  cancelling: 'Cancelling',
  cancelled: 'Cancelled',
  completed: 'Verified',
  rejected: 'Rejected',
  failed: 'Failed',
  interrupted: 'Interrupted',
};
const faultNames: Record<Fault, string> = {
  none: 'No introduced fault',
  'corrupt-backup': 'Corrupt a copied backup file',
  'missing-wal': 'Withhold the target WAL segment',
  'unreachable-target': 'Request an unrecorded restore point',
};
const format = (value: number) => new Intl.NumberFormat('en-CA').format(value);
const clock = (value: string) => new Date(value).toISOString().slice(11, 23) + ' UTC';
const completed = (job: Job | null) => job && ['completed', 'rejected'].includes(job.state);

function Dialog({
  title,
  children,
  close,
  wide = false,
}: {
  title: string;
  children: ReactNode;
  close: () => void;
  wide?: boolean;
}) {
  const element = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialogElement = element.current;
    const trigger = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const previousOverflow = document.body.style.overflow;
    dialogElement?.showModal();
    document.body.style.overflow = 'hidden';
    return () => {
      dialogElement?.close();
      document.body.style.overflow = previousOverflow;
      if (trigger?.isConnected) trigger.focus({ preventScroll: true });
    };
  }, []);
  return (
    <dialog
      ref={element}
      className={wide ? 'wide-dialog' : ''}
      aria-labelledby="dialog-title"
      onCancel={(event) => {
        event.preventDefault();
        close();
      }}
    >
      <div className="dialog-heading">
        <h2 id="dialog-title">{title}</h2>
        <button onClick={close} aria-label={`Close ${title}`} className="quiet">
          Close
        </button>
      </div>
      {children}
    </dialog>
  );
}

function Timeline({
  report,
  target,
  select,
}: {
  report: Report | undefined;
  target: Target;
  select: (target: Target) => void;
}) {
  const points = report?.points || [];
  return (
    <section className="recovery-stage" aria-label="Recorded recovery timeline">
      <div className="stage-heading">
        <span>Physical backup & archived WAL</span>
        <span className="mono">Timeline {report?.primary?.timeline_id || '—'}</span>
      </div>
      <div className="recovery-track">
        <div className="backup-anchor">
          <span className="backup-symbol" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          <strong>Base backup</strong>
          <span>{report?.backup ? 'SHA256 manifest verified' : 'Create a capture to begin'}</span>
        </div>
        <div className="point-track">
          <div className="track-line" aria-hidden="true" />
          {(points.length
            ? points
            : ['imported_baseline', 'before_bulk_delete', 'after_bulk_delete'].map(
                (name) => ({ name }) as Point,
              )
          ).map((point, index) => (
            <button
              key={point.name}
              className={`point ${target === point.name ? 'selected' : ''}`}
              disabled={!points.length}
              onClick={() => select(point.name)}
              aria-pressed={target === point.name}
            >
              <span className="point-stem" aria-hidden="true" />
              <span className="point-time mono" title={point.observed_at}>
                {point.observed_at ? clock(point.observed_at) : 'Not captured'}
              </span>
              <strong>{targetNames[point.name]}</strong>
              <span>{point.rows === undefined ? '—' : `${format(point.rows)} rows`}</span>
              <code>{point.lsn || 'No LSN'}</code>
              <span className="point-context">
                {index === 0
                  ? 'Source import'
                  : index === 1
                    ? '5 local notes · 7-row rollback'
                    : 'Authored committed deletion'}
              </span>
            </button>
          ))}
        </div>
      </div>
      <div className="wal-heading">
        <span>Archived segments</span>
        <span>
          Ordered by WAL position · {report?.primary?.wal_segment_size || '1 MB'} per segment
        </span>
      </div>
      <ol className="wal-strip" aria-label="Retained WAL files">
        {(report?.wal || []).map((item) => (
          <li
            key={item.file}
            className={item.kind === 'history' ? 'history-file' : ''}
            title={`${item.file} · ${format(item.bytes)} bytes`}
          >
            <span>{item.kind === 'history' ? 'Backup history' : item.file.slice(-8)}</span>
            <i aria-hidden="true" />
          </li>
        ))}
      </ol>
      {!report && (
        <p className="stage-empty">
          The captured timeline will contain actual PostgreSQL restore-point LSNs and archived
          files.
        </p>
      )}
    </section>
  );
}

function RowInspector({ row, labels }: { row: PairedRow; labels: [string, string] }) {
  const fields: [string, string][] = [
    ['time', 'Occurrence (UTC)'],
    ['type', 'Catalog type'],
    ['mag', 'Magnitude'],
    ['magType', 'Magnitude type'],
    ['depth', 'Depth (km)'],
    ['latitude', 'Latitude (°)'],
    ['longitude', 'Longitude (°)'],
    ['place', 'Publisher location'],
    ['updated', 'Publisher updated (UTC)'],
    ['status', 'Publisher review status'],
    ['net', 'Network'],
    ['locationSource', 'Location source'],
    ['magSource', 'Magnitude source'],
  ];
  return (
    <section className="row-inspector" aria-label="Selected row comparison">
      <div className="inspector-heading">
        <h3>
          Record <code>{row.id}</code>
        </h3>
        <span className="state-label">{row.state.replaceAll('-', ' ')}</span>
      </div>
      <div className="paired-records">
        {[row.left, row.right].map((value, index) => (
          <article key={index}>
            <h4>{labels[index]}</h4>
            {value ? (
              <dl>
                {fields.map(([key, label]) => (
                  <div key={key}>
                    <dt>{label}</dt>
                    <dd>
                      {value.source_record[key] || <span className="muted">Not supplied</span>}
                    </dd>
                  </div>
                ))}
                <div className="local-note">
                  <dt>Authored local note</dt>
                  <dd>{value.local_note || 'None'}</dd>
                </div>
              </dl>
            ) : (
              <div className="absent-record">
                <strong>Record absent</strong>
                <p>
                  This working copy does not contain the event ID. The original publisher source is
                  retained separately.
                </p>
              </div>
            )}
          </article>
        ))}
      </div>
    </section>
  );
}

function App() {
  const [source, setSource] = useState<Source | null>(null);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [selected, setSelected] = useState('');
  const [job, setJob] = useState<Job | null>(null);
  const [capture, setCapture] = useState<Job | null>(null);
  const [target, setTarget] = useState<Target>('before_bulk_delete');
  const [tab, setTab] = useState<'rows' | 'activity'>('rows');
  const [dialog, setDialog] = useState<
    'capture' | 'restore' | 'source' | 'artifacts' | 'row' | null
  >(null);
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  const [title, setTitle] = useState('October catalog / recovery rehearsal');
  const [deleteCount, setDeleteCount] = useState(100);
  const [fault, setFault] = useState<Fault>('none');
  const [page, setPage] = useState<RowPage | null>(null);
  const [rowsError, setRowsError] = useState('');
  const [filter, setFilter] = useState('changed');
  const [searchDraft, setSearchDraft] = useState('');
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  const [rowId, setRowId] = useState('');
  const submission = useRef<{ signature: string; key: string } | null>(null);
  const submitting = useRef(false);
  const selectedRevision = jobs.find((item) => item.id === selected)?.revision;

  useEffect(() => {
    let active = true;
    request<Source>('/api/source')
      .then((value) => {
        if (active) setSource(value);
      })
      .catch((error) => {
        if (active) setMessage(String(error.message));
      });
    let timer: ReturnType<typeof setTimeout>;
    async function poll() {
      try {
        const state = await request<{ jobs: Job[]; worker_error: string | null }>('/api/state');
        if (!active) return;
        setJobs(state.jobs);
        setSelected(
          (previous) =>
            previous ||
            state.jobs.find(
              (item) => item.state === 'completed' && item.payload.specification.kind === 'restore',
            )?.id ||
            state.jobs[0]?.id ||
            '',
        );
        if (state.worker_error) setMessage(state.worker_error);
      } catch (error) {
        if (active) setMessage((error as Error).message);
      }
      if (active) timer = setTimeout(poll, 1000);
    }
    void poll();
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, []);

  useEffect(() => {
    let active = true;
    if (!selected) {
      setJob(null);
      return;
    }
    setRowsError('');
    request<Job>(`/api/jobs/${selected}`)
      .then((value) => {
        if (!active) return;
        setJob(value);
        if (value.payload.specification.kind === 'restore')
          setTarget(value.payload.specification.target);
      })
      .catch((error) => {
        if (active) setMessage(error.message);
      });
    return () => {
      active = false;
    };
  }, [selected, selectedRevision]);

  // Running progress is separate from durable revision changes.
  useEffect(() => {
    if (!job || !['running', 'cancelling'].includes(job.state)) return;
    let active = true;
    const timer = setInterval(() => {
      request<Job>(`/api/jobs/${job.id}`)
        .then((value) => {
          if (active) setJob(value);
        })
        .catch((error) => {
          if (active) setMessage(error.message);
        });
    }, 800);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [job?.id, job?.state]);

  const parentId =
    job?.payload.specification.kind === 'restore' ? job.payload.specification.capture_id : '';
  useEffect(() => {
    let active = true;
    if (!job) {
      setCapture(null);
      return;
    }
    if (job.payload.specification.kind === 'capture') {
      setCapture(job);
      return;
    }
    setCapture(null);
    request<Job>(`/api/jobs/${parentId}`)
      .then((value) => {
        if (active) setCapture(value);
      })
      .catch((error) => {
        if (active) setMessage(error.message);
      });
    return () => {
      active = false;
    };
  }, [job, parentId]);

  useEffect(() => {
    let active = true;
    setPage(null);
    if (!job || !completed(job)) return;
    const params = new URLSearchParams({ offset: String(offset), limit: '25', filter, search });
    request<RowPage>(`/api/jobs/${job.id}/rows?${params}`)
      .then((value) => {
        if (!active) return;
        setPage(value);
        setRowsError('');
        setRowId((previous) =>
          value.rows.some((row) => row.id === previous) ? previous : value.rows[0]?.id || '',
        );
      })
      .catch((error) => {
        if (active) setRowsError(error.message);
      });
    return () => {
      active = false;
    };
  }, [job?.id, job?.revision, job?.state, offset, filter, search]);

  function choose(id: string) {
    setSelected(id);
    setJob(null);
    setPage(null);
    setCapture(null);
    setOffset(0);
    setMessage('');
    setRowId('');
    setSearch('');
    setSearchDraft('');
    setDialog(null);
    window.scrollTo({ top: 0, behavior: 'instant' });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (submitting.current) return;
    const spec: Specification =
      dialog === 'capture'
        ? ({ kind: 'capture', title, delete_count: deleteCount } as CaptureSpec)
        : { kind: 'restore', title, capture_id: capture!.id, target, fault };
    const signature = JSON.stringify(spec);
    if (submission.current?.signature !== signature)
      submission.current = { signature, key: crypto.randomUUID() };
    submitting.current = true;
    setBusy(true);
    setMessage('');
    try {
      const result = await request<{ id: string }>('/api/jobs', spec, submission.current.key);
      submission.current = null;
      choose(result.id);
      setDialog(null);
      const state = await request<{ jobs: Job[] }>('/api/state');
      setJobs(state.jobs);
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  }

  async function cancel() {
    if (!job || busy) return;
    setBusy(true);
    setMessage('');
    try {
      setJob(await request<Job>(`/api/jobs/${job.id}/cancel`, { revision: job.revision }));
    } catch (error) {
      setMessage((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function openRestore() {
    setTitle(`${targetNames[target]} / test restore`);
    setFault('none');
    setMessage('');
    setDialog('restore');
  }
  const point = capture?.report?.points?.find((item) => item.name === target);
  const currentRow = page?.rows.find((row) => row.id === rowId);
  const status = job ? states[job.state] || job.state : 'No capture';
  const activePhase = job?.progress?.at(-1)?.phase.replaceAll('_', ' ');

  return (
    <>
      <header className="topbar">
        <a className="wordmark" href="/">
          Snapshot Pantry
        </a>
        <span className="product-kind">PostgreSQL recovery</span>
        <div className="header-actions">
          <button onClick={() => setDialog('source')} className="quiet">
            Source & scope
          </button>
          <a href="/legacy/" className="quiet-link">
            File snapshots
          </a>
        </div>
      </header>
      <main>
        <section className="study-heading">
          <div>
            <span className="eyebrow">USGS ComCat · October 2026 UTC</span>
            <h1>{job?.payload.specification.title || 'Recovery rehearsal'}</h1>
          </div>
          <button
            className="primary"
            disabled={busy}
            onClick={() => {
              setTitle('October catalog / recovery rehearsal');
              setMessage('');
              setDialog('capture');
            }}
          >
            New capture
          </button>
        </section>
        <div className="study-controls">
          <label>
            Study history
            <select
              aria-label="Study history"
              disabled={busy}
              value={selected}
              onChange={(event) => choose(event.target.value)}
            >
              <option value="" disabled>
                Select a capture or restore
              </option>
              {jobs.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.payload.specification.title} · {states[item.state]}
                </option>
              ))}
            </select>
          </label>
          <div className="study-status">
            <span className={`status ${job?.state || 'empty'}`} role="status">
              {status}
            </span>
            <span className="mono">
              {activePhase ||
                (job?.report
                  ? `${job.report.native.elapsed_seconds.toFixed(2)} s native execution`
                  : '')}
            </span>
            {job && ['queued', 'running'].includes(job.state) && (
              <button className="danger quiet" onClick={cancel} disabled={busy}>
                Cancel job
              </button>
            )}
          </div>
        </div>
        {message && (
          <p className="notice" role="alert">
            {message}
          </p>
        )}
        {job?.error && (
          <p className="notice" role="alert">
            {job.error}
          </p>
        )}
        <Timeline report={capture?.report} target={target} select={setTarget} />
        <div className="target-bar">
          <div>
            <span className="eyebrow">Selected recovery point</span>
            <strong>{targetNames[target]}</strong>
            <span>
              {point
                ? `${format(point.rows)} recorded rows · ${point.notes} local notes · LSN ${point.lsn}`
                : `${format(source?.rows || 0)} frozen source records available`}
            </span>
          </div>
          <div className="target-actions">
            {job && completed(job) && (
              <button className="quiet" onClick={() => setDialog('artifacts')}>
                Inspect artifacts
              </button>
            )}
            <button
              className="primary"
              disabled={!capture?.report || capture.state !== 'completed' || busy}
              onClick={openRestore}
            >
              Test restore
            </button>
          </div>
        </div>
        {job?.report?.rejection && (
          <section className="rejection">
            <span className="status rejected">Restore rejected</span>
            <h2>
              {job.report.fault === 'corrupt-backup'
                ? 'Backup verification failed'
                : 'The recovery target was not reached'}
            </h2>
            <p>{job.report.rejection}</p>
            <p className="muted">
              The fault affected an isolated copy. The accepted capture remains unchanged.
            </p>
          </section>
        )}
        {job?.report?.outcome === 'restored' && (
          <div className="restore-proof">
            <strong>
              {format(job.report.comparison!.recovered_rows)} rows recovered into this test restore
            </strong>
            <span>Paused at {job.report.recovery!.replay_lsn}</span>
            <span>Promoted to timeline {job.report.promoted!.timeline_id}</span>
            <span>Exact source and local-note checks passed</span>
          </div>
        )}
        <div className="section-toolbar">
          <div role="tablist" aria-label="Study evidence">
            <button role="tab" aria-selected={tab === 'rows'} onClick={() => setTab('rows')}>
              Row comparison
            </button>
            <button
              role="tab"
              aria-selected={tab === 'activity'}
              onClick={() => setTab('activity')}
            >
              Execution history
            </button>
          </div>
          {job && completed(job) && (
            <div className="export-links">
              <a href={`/api/jobs/${job.id}/receipt`} download>
                Receipt JSON
              </a>
              <a href={`/api/jobs/${job.id}/archive`} download>
                Evidence ZIP
              </a>
            </div>
          )}
        </div>
        {tab === 'activity' ? (
          <section className="execution" aria-label="Execution history">
            {job?.events?.map((event) => (
              <div className="execution-event" key={event.sequence}>
                <time className="mono">{clock(event.at)}</time>
                <strong>{event.kind.replaceAll('-', ' ')}</strong>
                <span>{(event.detail.state as string) || ''}</span>
                <code>
                  {typeof event.detail.manifest_sha256 === 'string'
                    ? event.detail.manifest_sha256.slice(0, 20) + '…'
                    : ''}
                </code>
              </div>
            ))}
            <p className="scope-note">
              Database commits and artifact acceptance are separate boundaries. Accepted packages
              are reconciled after an interrupted owner; unaccepted partial output stays in staging.
            </p>
          </section>
        ) : (
          <section className="comparison" aria-label="Original and restored row comparison">
            <div className="comparison-controls">
              <label>
                Rows
                <select
                  value={filter}
                  onChange={(event) => {
                    setFilter(event.target.value);
                    setOffset(0);
                  }}
                >
                  <option value="changed">Different rows</option>
                  <option value="all">All rows</option>
                </select>
              </label>
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  setSearch(searchDraft);
                  setOffset(0);
                }}
              >
                <label>
                  Event ID or location
                  <input
                    value={searchDraft}
                    onChange={(event) => setSearchDraft(event.target.value)}
                    maxLength={80}
                  />
                </label>
                <button type="submit" className="quiet">
                  Find records
                </button>
              </form>
              <span>
                {page
                  ? `${format(page.total)} matching rows`
                  : completed(job)
                    ? 'Reading verified rows…'
                    : 'Rows appear after a verified native result'}
              </span>
            </div>
            {rowsError && (
              <p className="notice" role="alert">
                {rowsError}
              </p>
            )}
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Catalog event</th>
                    <th>Occurrence (UTC)</th>
                    <th>Magnitude</th>
                    <th>{page?.labels[0] || 'Original'}</th>
                    <th>{page?.labels[1] || 'Restored'}</th>
                    <th>
                      <span className="sr-only">Selection</span>
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {page?.rows.map((row) => {
                    const original = (row.right || row.left)!.source_record;
                    return (
                      <tr key={row.id} className={row.id === rowId ? 'selected-row' : ''}>
                        <td>
                          <strong className="mono">{row.id}</strong>
                          <span>{original.place || 'Location not supplied'}</span>
                        </td>
                        <td className="mono">{original.time.replace('T', ' ').replace('Z', '')}</td>
                        <td className="mono">
                          {original.mag || '—'} {original.magType}
                        </td>
                        <td>
                          <span className={row.left ? 'present' : 'absent'}>
                            {row.left ? 'Present' : 'Absent'}
                          </span>
                        </td>
                        <td>
                          <span className={row.right ? 'present' : 'absent'}>
                            {row.right ? 'Present' : 'Absent'}
                          </span>
                        </td>
                        <td>
                          <button
                            className="quiet"
                            aria-pressed={row.id === rowId}
                            aria-label={`Inspect event ${row.id}`}
                            onClick={() => {
                              setRowId(row.id);
                              setDialog('row');
                            }}
                          >
                            Inspect
                          </button>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {page && page.total === 0 && (
              <p className="empty-rows">
                {job?.state === 'rejected'
                  ? 'No restored rows were accepted for this rejected experiment.'
                  : 'No rows match the current comparison filter.'}
              </p>
            )}
            {page && page.total > 25 && (
              <div className="pagination">
                <button
                  className="quiet"
                  disabled={offset === 0}
                  onClick={() => setOffset(Math.max(0, offset - 25))}
                >
                  Previous
                </button>
                <span>
                  {offset + 1}–{Math.min(offset + 25, page.total)} of {format(page.total)}
                </span>
                <button
                  className="quiet"
                  disabled={offset + 25 >= page.total}
                  onClick={() => setOffset(offset + 25)}
                >
                  Next
                </button>
              </div>
            )}
          </section>
        )}
      </main>
      <footer>
        <span>Source: U.S. Geological Survey · {format(source?.rows || 0)} catalog records</span>
        <span>Local notes, deletions and failure schedules are authored exercises.</span>
        <a href="https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits">
          Data terms
        </a>
      </footer>
      {dialog === 'row' && currentRow && page && (
        <Dialog title={`Record comparison · ${currentRow.id}`} close={() => setDialog(null)} wide>
          <RowInspector row={currentRow} labels={page.labels} />
        </Dialog>
      )}
      {(dialog === 'capture' || dialog === 'restore') && (
        <Dialog
          title={dialog === 'capture' ? 'Capture a recovery history' : 'Test a named restore point'}
          close={() => {
            if (!busy) setDialog(null);
          }}
        >
          <form onSubmit={submit} className="task-form">
            <label>
              Study title
              <input
                value={title}
                onChange={(event) => setTitle(event.target.value)}
                maxLength={80}
                required
              />
            </label>
            {dialog === 'capture' ? (
              <>
                <label>
                  Authored bulk deletion
                  <select
                    value={deleteCount}
                    onChange={(event) => setDeleteCount(Number(event.target.value))}
                  >
                    <option value={20}>20 working-copy rows</option>
                    <option value={100}>100 working-copy rows</option>
                    <option value={250}>250 working-copy rows</option>
                  </select>
                </label>
                <ol className="protocol">
                  <li>Import all {format(source?.rows || 0)} original catalog records.</li>
                  <li>Take and verify a physical base backup.</li>
                  <li>Commit five local notes; roll back a separate seven-row deletion.</li>
                  <li>Commit the selected working-copy deletion and archive WAL.</li>
                </ol>
              </>
            ) : (
              <>
                <label>
                  Named restore point
                  <select
                    value={target}
                    onChange={(event) => setTarget(event.target.value as Target)}
                  >
                    {Object.entries(targetNames).map(([key, value]) => (
                      <option value={key} key={key}>
                        {value}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Isolated fault
                  <select value={fault} onChange={(event) => setFault(event.target.value as Fault)}>
                    {Object.entries(faultNames).map(([key, value]) => (
                      <option value={key} key={key}>
                        {value}
                      </option>
                    ))}
                  </select>
                </label>
                <p>
                  Uses a copy of the accepted backup and archived WAL. A successful restore must
                  pause at the recorded LSN and match every expected row before promotion.
                </p>
              </>
            )}
            {message && (
              <p className="notice" role="alert">
                {message}
              </p>
            )}
            <div className="resource-note">
              One isolated PostgreSQL 18.7 container · 768 MiB · 1.5 CPU · no network or host
              database ports
            </div>
            <button className="primary" type="submit" disabled={busy}>
              {busy
                ? 'Submitting…'
                : dialog === 'capture'
                  ? 'Start native capture'
                  : 'Start native restore'}
            </button>
          </form>
        </Dialog>
      )}
      {dialog === 'source' && source && (
        <Dialog title="Source & interpretation" close={() => setDialog(null)} wide>
          <p>{source.attribution}</p>
          <dl className="source-details">
            <div>
              <dt>Cohort</dt>
              <dd>{source.title}</dd>
            </div>
            <div>
              <dt>Retrieved</dt>
              <dd>{source.retrieved_at}</dd>
            </div>
            <div>
              <dt>Exact CSV</dt>
              <dd>
                {format(source.csv.bytes)} bytes ·{' '}
                <a href="/api/source/csv" download>
                  Download original CSV
                </a>
              </dd>
            </div>
            <div>
              <dt>SHA256</dt>
              <dd>
                <code>{source.csv.sha256}</code>
              </dd>
            </div>
            <div>
              <dt>Event types</dt>
              <dd>
                {Object.entries(source.acquisition.types).map(([kind, count]) => (
                  <span className="type-count" key={kind}>
                    {kind}: {format(count)}
                  </span>
                ))}
              </dd>
            </div>
          </dl>
          <ul className="scope-list">
            {source.limits.map((limit) => (
              <li key={limit}>{limit}</li>
            ))}
          </ul>
          <p>{source.terms.summary}</p>
          <a href={source.query}>Exact publisher query</a>
        </Dialog>
      )}
      {dialog === 'artifacts' && job?.report && (
        <Dialog title="Native artifacts & receipt" close={() => setDialog(null)} wide>
          <div className="artifact-links">
            <a href={`/api/jobs/${job.id}/receipt`} download>
              Download receipt JSON
            </a>
            <a href={`/api/jobs/${job.id}/archive`} download>
              Download complete evidence ZIP
            </a>
          </div>
          <dl className="source-details">
            <div>
              <dt>Operation</dt>
              <dd>
                {job.report.kind} · {job.report.outcome}
              </dd>
            </div>
            <div>
              <dt>Native version</dt>
              <dd>{job.report.versions[0]}</dd>
            </div>
            <div>
              <dt>Method</dt>
              <dd>
                <code>{job.payload.method.id}</code>
              </dd>
            </div>
            <div>
              <dt>Accepted manifest</dt>
              <dd>
                <code>{job.manifest_sha}</code>
              </dd>
            </div>
            <div>
              <dt>Native container</dt>
              <dd>
                <code>{job.report.native.container}</code>
              </dd>
            </div>
            <div>
              <dt>Evidence</dt>
              <dd>
                {job.report.kind === 'capture'
                  ? 'Physical base backup, archived WAL, backup manifest, three SQL row snapshots and native logs.'
                  : 'Native verification/recovery logs, actual paused state and restored SQL rows when accepted. Rejected cases contain no accepted restored rows.'}
              </dd>
            </div>
          </dl>
          <details>
            <summary>Structured native report</summary>
            <pre>{JSON.stringify(job.report, null, 2)}</pre>
          </details>
        </Dialog>
      )}
    </>
  );
}

createRoot(document.getElementById('root')!).render(<App />);
