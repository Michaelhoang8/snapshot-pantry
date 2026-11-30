export type Target = 'imported_baseline' | 'before_bulk_delete' | 'after_bulk_delete';
export type Fault = 'none' | 'corrupt-backup' | 'missing-wal' | 'unreachable-target';
export type CaptureSpec = { kind: 'capture'; title: string; delete_count: number };
export type RestoreSpec = {
  kind: 'restore';
  title: string;
  capture_id: string;
  target: Target;
  fault: Fault;
};
export type Specification = CaptureSpec | RestoreSpec;
export interface Point {
  name: Target;
  lsn: string;
  wal_file: string;
  observed_at: string;
  rows: number;
  notes: number;
}
export interface Admission {
  specification: Specification;
  source_id: string;
  method: { id: string };
  capture?: { target: Point; delete_count: number };
}
export interface Report {
  kind: 'capture' | 'restore';
  outcome: 'captured' | 'restored' | 'backup-rejected' | 'recovery-rejected';
  request: Admission;
  native: { elapsed_seconds: number; started_at: string; container: string };
  versions: string[];
  points?: Point[];
  wal?: { file: string; bytes: number; kind: string }[];
  backup?: {
    native_manifest_verified: boolean;
    manifest_sha256: string;
    unpacked_bytes: number;
    wal_ranges: unknown[];
  };
  primary?: { system_identifier: string; timeline_id: number; wal_segment_size: string };
  target?: Point;
  capture_id?: string;
  fault?: Fault;
  native_manifest_verified?: boolean;
  recovery?: {
    recovery: boolean;
    pause_state: string;
    replay_lsn: string;
    rows: number;
    notes: number;
  };
  promoted?: { timeline_id: number };
  rejection?: string;
  comparison?: {
    original_current_rows: number;
    restored_rows: number;
    recovered_rows: number;
    restored_local_notes: number;
    source_fields_changed: number;
  };
}
export interface Job {
  id: string;
  state: string;
  revision: number;
  payload: Admission;
  created: string;
  updated: string;
  error: string | null;
  manifest_sha: string | null;
  report?: Report;
  events?: { sequence: number; at: string; kind: string; detail: Record<string, unknown> }[];
  progress?: { phase: string }[];
}
export interface RecordValue {
  event_id: string;
  source_record: Record<string, string>;
  local_note: string;
}
export interface PairedRow {
  id: string;
  left: RecordValue | null;
  right: RecordValue | null;
  state: string;
}
export interface RowPage {
  rows: PairedRow[];
  total: number;
  offset?: number;
  limit?: number;
  labels: [string, string];
}
export interface Source {
  title: string;
  attribution: string;
  retrieved_at: string;
  query: string;
  rows: number;
  csv: { bytes: number; sha256: string };
  terms: { url: string; summary: string };
  acquisition: { types: Record<string, number>; first_time: string; last_time: string };
  limits: string[];
}
