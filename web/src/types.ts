export interface ChapterBudget {
  min_chars: number | null;
  max_chars: number | null;
}

export interface ChapterInfo {
  id: string;
  number: number | null;
  is_numbered: boolean;
  zone: string;
  title: string;
  file: string;
  section_count: number;
  char_count: number;
  cjk_chars: number;
  latin_words: number;
  word_equiv: number;
  figure_count: number;
  table_count: number;
  equation_count: number;
  cite_count: number;
  unique_cite_count: number;
  figure_density_per_10k: number;
  table_density_per_10k: number;
  cite_density_per_10k: number;
  budget: ChapterBudget | null;
}

export interface TodoItem {
  id: string;
  macro: string;
  text: string;
  raw: string;
  file: string;
  line: number;
  chapter_id: string;
  chapter_num: number | null;
  chapter_title: string;
  section_title: string;
  context: string;
}

export interface OverviewResponse {
  project: {
    name: string;
    tex_root: string;
    main_tex: string;
    config_path: string | null;
    cache_dir: string;
    todo_macros: string[];
  };
  summary: {
    tex_file_count: number;
    chapter_count: number;
    section_count: number;
    total_chars: number;
    total_cjk_chars: number;
    figure_count: number;
    figure_asset_count: number;
    multi_image_figure_count: number;
    orphan_figure_count: number;
    stale_figure_count: number;
    table_count: number;
    complex_table_count: number;
    equation_count: number;
    bib_entry_count: number;
    cited_bib_count: number;
    uncited_bib_count: number;
    missing_cite_count: number;
    todo_count: number;
  };
  chapters: ChapterInfo[];
  todos: TodoItem[];
  bib_summary: {
    entry_count: number;
    cited_count: number;
    uncited_count: number;
    missing_count: number;
    missing_keys: string[];
  };
  external_checks_configured: number;
  revision: number;
  updated_at: string;
}

export interface RefContext {
  file: string;
  line: number;
  chapter_id: string;
  chapter_num: number | null;
  chapter_title: string;
  section_title: string;
  snippet: string;
}

export interface FigureSourceAttribution {
  rel_path: string;
  name: string;
  ext: string;
  match_type: string;
  source_mtime: number;
  is_stale: boolean;
  stale_delta_sec: number;
}

export interface FigureAsset {
  asset_id: string;
  exists: boolean;
  rel_path: string;
  filename: string;
  ext: string;
  size_bytes?: number;
  mtime?: number;
  pages?: number;
  width_pt: number | null;
  height_pt: number | null;
  width_mm: number | null;
  height_mm: number | null;
  aspect_ratio: number | null;
  index: number;
  raw_target: string;
  options: string;
  subcaption: string;
  sources: FigureSourceAttribution[];
  is_stale: boolean;
}

export interface FigureItem {
  id: string;
  number: string;
  label: string;
  labels: string[];
  caption_zh: string;
  caption_en: string;
  file: string;
  line: number;
  chapter_id: string;
  chapter_num: number | null;
  chapter_title: string;
  section_title: string;
  is_multi_image: boolean;
  asset_count: number;
  assets: FigureAsset[];
  has_source: boolean;
  is_stale: boolean;
  refs: RefContext[];
  ref_count: number;
}

export interface OrphanFigure {
  asset_id: string;
  rel_path: string;
  filename: string;
  ext: string;
  size_bytes: number;
  width_pt: number | null;
  height_pt: number | null;
  width_mm: number | null;
  height_mm: number | null;
  aspect_ratio: number | null;
}

export interface FiguresResponse {
  figures: FigureItem[];
  orphan_figures: OrphanFigure[];
  chapters: { id: string; number: number | null; title: string }[];
  revision: number;
  updated_at: string;
}

export interface TableSegment {
  type: "text" | "math" | "bold" | "todo";
  value: string;
}

export interface TableCell {
  col_index: number;
  colspan: number;
  rowspan: number;
  align: "left" | "center" | "right";
  raw: string;
  plain: string;
  segments: TableSegment[];
  numbers: string[];
}

export interface TableItem {
  id: string;
  number: string;
  label: string;
  labels: string[];
  caption_zh: string;
  caption_en: string;
  file: string;
  line: number;
  chapter_id: string;
  chapter_num: number | null;
  chapter_title: string;
  section_title: string;
  raw_latex: string;
  env: string | null;
  col_count: number;
  row_count: number;
  header_rows: TableCell[][];
  body_rows: TableCell[][];
  has_complex_macros: boolean;
  fallback_reasons: string[];
  numeric_tokens: string[];
  refs: RefContext[];
  ref_count: number;
}

export interface TablesResponse {
  tables: TableItem[];
  chapters: { id: string; number: number | null; title: string }[];
  revision: number;
  updated_at: string;
}

export interface SearchTableHit {
  table_id: string;
  table_number: string;
  table_label: string;
  caption_zh: string;
  caption_en: string;
  chapter_id: string;
  chapter_title: string;
  file: string;
  line: number;
  row: number;
  col: number;
  is_header: boolean;
  cell_text: string;
}

export interface SearchProseHit {
  file: string;
  line: number;
  chapter_id: string;
  chapter_num: number | null;
  chapter_title: string;
  text: string;
}

export interface SearchResponse {
  query: string;
  scope: "all" | "tables" | "prose";
  table_hits: SearchTableHit[];
  prose_hits: SearchProseHit[];
  total_hits: number;
}

export interface ExternalCheckResult {
  name: string;
  cmd: string[];
  status: "pass" | "warn" | "fail";
  returncode: number;
  duration_ms: number;
  ran_at: string;
  summary: string;
  format: "json" | "text";
  json_output: unknown;
  stdout: string;
  stderr: string;
}

export interface ChecksResponse {
  checks: ExternalCheckResult[];
  revision: number;
  updated_at: string;
}
