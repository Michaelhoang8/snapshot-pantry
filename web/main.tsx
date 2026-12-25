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
  imported_baseline: 'Just the originals',
  before_bulk_delete: 'Right before the deletion',
  after_bulk_delete: 'After the deletion',
};
const states: Record<string, string> = {
  queued: 'Queued',
  running: 'Running',
  cancelling: 'Cancelling',
  cancelled: 'Cancelled',
  completed: 'Worked',
  rejected: 'Didn’t work',
  failed: 'Failed',
  interrupted: 'Interrupted',
};
const faultNames: Record<Fault, string> = {
  none: 'Nothing goes wrong',
  'corrupt-backup': 'The copy is damaged',
  'missing-wal': 'Some of the changes are missing',
  'unreachable-target': 'Ask for a moment that was never marked',
};
const format = (value: number) => new Intl.NumberFormat('en-CA').format(value);
const clock = (value: string) => new Date(value).toISOString().slice(11, 23) + ' UTC';
const words: Record<string, string> = {
  'Captured current': 'Before restoring',
  'Restored target': 'After restoring',
};
const say = (label: string) => words[label] || label;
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
    <section className="recovery-stage" aria-label="Moments you can go back to">
      <div className="stage-heading">
        <span>The full copy, then every change after it</span>
        <span className="mono">PostgreSQL 18.7</span>
      </div>
      <div className="recovery-track">
        <div className="backup-anchor">
          <span className="backup-symbol" aria-hidden="true">
            <i />
            <i />
            <i />
          </span>
          <strong>Full copy</strong>
          <span>{report?.backup ? 'Checked, and it’s good' : 'Make one to begin'}</span>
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
                {point.observed_at ? clock(point.observed_at) : 'Not yet'}
              </span>
              <strong>{targetNames[point.name]}</strong>
              <span>{point.rows === undefined ? '—' : `${format(point.rows)} rows`}</span>
              <code>{point.lsn || '—'}</code>
              <span className="point-context">
                {index === 0
                  ? 'All 11,489 records go in'
                  : index === 1
                    ? '5 notes added'
                    : 'Records deleted on purpose'}
              </span>
            </button>
          ))}
        </div>
      </div>
      <div className="wal-heading">
        <span>Written-down changes</span>
        <span>
          In order, up to 1 MB each
        </span>
      </div>
      <ol className="wal-strip" aria-label="Files of written-down changes">
        {(report?.wal || []).map((item) => (
          <li
            key={item.file}
            className={item.kind === 'history' ? 'history-file' : ''}
            title={`${item.file} · ${format(item.bytes)} bytes`}
          >
            <span>{item.kind === 'history' ? 'Copy made' : item.file.slice(-8)}</span>
            <i aria-hidden="true" />
          </li>
        ))}
      </ol>
      {!report && (
        <p className="stage-empty">
          Once you make a copy, the moments you can go back to show up here.
        </p>
      )}
    </section>
  );
}

function RowInspector({ row, labels }: { row: PairedRow; labels: [string, string] }) {
  const fields: [string, string][] = [
    ['time', 'When (UTC)'],
    ['type', 'Type'],
    ['mag', 'Magnitude'],
    ['magType', 'Kind of magnitude'],
    ['depth', 'Depth (km)'],
    ['latitude', 'Latitude (°)'],
    ['longitude', 'Longitude (°)'],
    ['place', 'Place'],
    ['updated', 'Last updated (UTC)'],
    ['status', 'Checked by a person'],
    ['net', 'Network'],
    ['locationSource', 'Location source'],
    ['magSource', 'Magnitude source'],
  ];
  return (
    <section className="row-inspector" aria-label="One record, before and after">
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
                  <dt>Note</dt>
                  <dd>{value.local_note || 'None'}</dd>
                </div>
              </dl>
            ) : (
              <div className="absent-record">
                <strong>Not there</strong>
                <p>
                  This copy of the database doesn’t have it.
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
  const [title, setTitle] = useState('October earthquakes');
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
    setTitle(`Practice restore: ${targetNames[target].toLowerCase()}`);
    setFault('none');
    setMessage('');
    setDialog('restore');
  }
  const point = capture?.report?.points?.find((item) => item.name === target);
  const currentRow = page?.rows.find((row) => row.id === rowId);
  const status = job ? states[job.state] || job.state : 'Nothing yet';
  const activePhase = job?.progress?.at(-1)?.phase.replaceAll('_', ' ');

  return (
    <>
      <header className="topbar">
        <a className="wordmark" href="/">
          Snapshot Pantry
        </a>
        <span className="product-kind">Backups</span>
        <div className="header-actions">
          <button onClick={() => setDialog('source')} className="quiet">
            About the data
          </button>
          <a href="/legacy/" className="quiet-link">
            File copies
          </a>
        </div>
      </header>
      <main>
        <section className="study-heading">
          <div>
            <span className="eyebrow">Real earthquakes, October 2026</span>
            <h1>{job?.payload.specification.title || 'Backups and practice restores'}</h1>
          </div>
          <button
            className="primary"
            disabled={busy}
            onClick={() => {
              setTitle('October earthquakes');
              setMessage('');
              setDialog('capture');
            }}
          >
            Make a copy
          </button>
        </section>
        <div className="study-controls">
          <label>
            Everything so far
            <select
              aria-label="Everything so far"
              disabled={busy}
              value={selected}
              onChange={(event) => choose(event.target.value)}
            >
              <option value="" disabled>
                Pick one
              </option>
              {jobs.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.payload.specification.title}, {states[item.state].toLowerCase()}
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
                  ? `${job.report.native.elapsed_seconds.toFixed(2)} seconds`
                  : '')}
            </span>
            {job && ['queued', 'running'].includes(job.state) && (
              <button className="danger quiet" onClick={cancel} disabled={busy}>
                Stop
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
            <span className="eyebrow">Go back to</span>
            <strong>{targetNames[target]}</strong>
            <span>
              {point
                ? `${format(point.rows)} records, ${point.notes} notes`
                : `${format(source?.rows || 0)} records ready to go in`}
            </span>
          </div>
          <div className="target-actions">
            {job && completed(job) && (
              <button className="quiet" onClick={() => setDialog('artifacts')}>
                See the details
              </button>
            )}
            <button
              className="primary"
              disabled={!capture?.report || capture.state !== 'completed' || busy}
              onClick={openRestore}
            >
              Try restoring
            </button>
          </div>
        </div>
        {job?.report?.rejection && (
          <section className="rejection">
            <span className="status rejected">The restore didn’t work</span>
            <h2>
              {job.report.fault === 'corrupt-backup'
                ? 'The copy is damaged'
                : 'It couldn’t get to that moment'}
            </h2>
            <p>{job.report.rejection}</p>
            <p className="muted">
              Only a spare was damaged. The real copy is fine.
            </p>
          </section>
        )}
        {job?.report?.outcome === 'restored' && (
          <div className="restore-proof">
            <strong>
              {format(job.report.comparison!.recovered_rows)} records came back
            </strong>
                                    <span>Every record and note was checked and matches</span>
          </div>
        )}
        <div className="section-toolbar">
          <div role="tablist" aria-label="Views">
            <button role="tab" aria-selected={tab === 'rows'} onClick={() => setTab('rows')}>
              Compare records
            </button>
            <button
              role="tab"
              aria-selected={tab === 'activity'}
              onClick={() => setTab('activity')}
            >
              What happened
            </button>
          </div>
          {job && completed(job) && (
            <div className="export-links">
              <a href={`/api/jobs/${job.id}/receipt`} download>
                Summary file
              </a>
              <a href={`/api/jobs/${job.id}/archive`} download>
                Everything as a ZIP
              </a>
            </div>
          )}
        </div>
        {tab === 'activity' ? (
          <section className="execution" aria-label="What happened">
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
              If something stops halfway, the half-finished result is set aside and never counted as
              a good copy.
            </p>
          </section>
        ) : (
          <section className="comparison" aria-label="Records before and after">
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
                  <option value="changed">Only what’s different</option>
                  <option value="all">Everything</option>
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
                  Search by place or ID
                  <input
                    value={searchDraft}
                    onChange={(event) => setSearchDraft(event.target.value)}
                    maxLength={80}
                  />
                </label>
                <button type="submit" className="quiet">
                  Search
                </button>
              </form>
              <span>
                {page
                  ? `${format(page.total)} records`
                  : completed(job)
                    ? 'Loading…'
                    : 'Records show up once a copy or restore works'}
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
                    <th>Earthquake</th>
                    <th>When (UTC)</th>
                    <th>Magnitude</th>
                    <th>{say(page?.labels[0] || 'Original')}</th>
                    <th>{say(page?.labels[1] || 'Restored')}</th>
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
                          <span>{original.place || 'No place given'}</span>
                        </td>
                        <td className="mono">{original.time.replace('T', ' ').replace('Z', '')}</td>
                        <td className="mono">
                          {original.mag || '—'} {original.magType}
                        </td>
                        <td>
                          <span className={row.left ? 'present' : 'absent'}>
                            {row.left ? 'There' : 'Gone'}
                          </span>
                        </td>
                        <td>
                          <span className={row.right ? 'present' : 'absent'}>
                            {row.right ? 'There' : 'Gone'}
                          </span>
                        </td>
                        <td>
                          <button
                            className="quiet"
                            aria-pressed={row.id === rowId}
                            aria-label={`Look at ${row.id}`}
                            onClick={() => {
                              setRowId(row.id);
                              setDialog('row');
                            }}
                          >
                            Look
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
                  ? 'Nothing came back, so there’s nothing to compare.'
                  : 'Nothing here.'}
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
        <span>Earthquakes from the U.S. Geological Survey</span>
        <span>The notes, deletions and failures are made on purpose for practice.</span>
        <a href="https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits">
          Data terms
        </a>
      </footer>
      {dialog === 'row' && currentRow && page && (
        <Dialog title={`Record ${currentRow.id}`} close={() => setDialog(null)} wide>
          <RowInspector row={currentRow} labels={page.labels.map(say) as [string, string]} />
        </Dialog>
      )}
      {(dialog === 'capture' || dialog === 'restore') && (
        <Dialog
          title={dialog === 'capture' ? 'Make a copy' : 'Try restoring'}
          close={() => {
            if (!busy) setDialog(null);
          }}
        >
          <form onSubmit={submit} className="task-form">
            <label>
              Name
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
                  How many records get deleted
                  <select
                    value={deleteCount}
                    onChange={(event) => setDeleteCount(Number(event.target.value))}
                  >
                    <option value={20}>20 records</option>
                    <option value={100}>100 records</option>
                    <option value={250}>250 records</option>
                  </select>
                </label>
                <ol className="protocol">
                  <li>All {format(source?.rows || 0)} earthquakes go into a new database.</li>
                  <li>A full copy is made and checked.</li>
                  <li>Five notes are added, and one small deletion is undone.</li>
                  <li>The records you chose are deleted. Every change is written down as it happens.</li>
                </ol>
              </>
            ) : (
              <>
                <label>
                  Go back to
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
                  What goes wrong
                  <select value={fault} onChange={(event) => setFault(event.target.value as Fault)}>
                    {Object.entries(faultNames).map(([key, value]) => (
                      <option value={key} key={key}>
                        {value}
                      </option>
                    ))}
                  </select>
                </label>
                <p>
                  This works on a spare, so the real copy stays safe. It only counts as working if every
                  record matches.
                </p>
              </>
            )}
            {message && (
              <p className="notice" role="alert">
                {message}
              </p>
            )}
            <div className="resource-note">
              This starts a real PostgreSQL database in its own container, with no network.
            </div>
            <button className="primary" type="submit" disabled={busy}>
              {busy
                ? 'Starting…'
                : dialog === 'capture'
                  ? 'Make the copy'
                  : 'Start the restore'}
            </button>
          </form>
        </Dialog>
      )}
      {dialog === 'source' && source && (
        <Dialog title="About the data" close={() => setDialog(null)} wide>
          <p>{source.attribution}</p>
          <dl className="source-details">
            <div>
              <dt>What</dt>
              <dd>{source.title}</dd>
            </div>
            <div>
              <dt>Retrieved</dt>
              <dd>{source.retrieved_at}</dd>
            </div>
            <div>
              <dt>File</dt>
              <dd>
                {format(source.csv.bytes)} bytes ·{' '}
                <a href="/api/source/csv" download>
                  Download it
                </a>
              </dd>
            </div>
            <div>
              <dt>Fingerprint</dt>
              <dd>
                <code>{source.csv.sha256}</code>
              </dd>
            </div>
            <div>
              <dt>Types</dt>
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
          <a href={source.query}>Where it came from</a>
        </Dialog>
      )}
      {dialog === 'artifacts' && job?.report && (
        <Dialog title="Details" close={() => setDialog(null)} wide>
          <div className="artifact-links">
            <a href={`/api/jobs/${job.id}/receipt`} download>
              Download the summary
            </a>
            <a href={`/api/jobs/${job.id}/archive`} download>
              Download everything as a ZIP
            </a>
          </div>
          <dl className="source-details">
            <div>
              <dt>What ran</dt>
              <dd>
                {job.report.kind} · {job.report.outcome}
              </dd>
            </div>
            <div>
              <dt>Version</dt>
              <dd>{job.report.versions[0]}</dd>
            </div>
            <div>
              <dt>Method</dt>
              <dd>
                <code>{job.payload.method.id}</code>
              </dd>
            </div>
            <div>
              <dt>Fingerprint of the result</dt>
              <dd>
                <code>{job.manifest_sha}</code>
              </dd>
            </div>
            <div>
              <dt>Container</dt>
              <dd>
                <code>{job.report.native.container}</code>
              </dd>
            </div>
            <div>
              <dt>What’s inside</dt>
              <dd>
                {job.report.kind === 'capture'
                  ? 'The full copy, the written-down changes, three lists of records and PostgreSQL’s own logs.'
                  : 'PostgreSQL’s own logs and the records that came back, if the restore worked.'}
              </dd>
            </div>
          </dl>
          <details>
            <summary>Full report</summary>
            <pre>{JSON.stringify(job.report, null, 2)}</pre>
          </details>
        </Dialog>
      )}
    </>
  );
}

createRoot(document.getElementById('root')!).render(<App />);
