export type EditionType = 'weekday' | 'saturday' | 'sunday';
export type SectionType = 'dexterous_hands' | 'expanded_embodied';
export type ThemeMode = 'light' | 'dark';

export interface DigestIndexItem {
  date: string;
  edition_type: EditionType;
  total_papers: number;
  dexterous_count: number;
  expanded_count: number;
  open_source_count: number;
  five_star_count: number;
  trend_preview: string;
  has_weekly_spotlight: boolean;
}

export interface DigestIndex {
  updated_at: string;
  total_days: number;
  total_papers: number;
  dates: DigestIndexItem[];
}

export interface WeeklyComparisonRow {
  theme: string;
  representative_papers: string[];
  core_route: string;
  real_robot_status: string;
  open_source_status: string;
  key_takeaway: string;
}

export interface TopReproduceProject {
  rank: number;
  title: string;
  arxiv_id: string;
  code_url: string | null;
  hardware_requirement: string;
  reproduce_reason: string;
}

export interface WeeklySpotlight {
  week_range: string;
  overview: string;
  comparison_table: WeeklyComparisonRow[];
  top_reproduce_projects: TopReproduceProject[];
}

export interface PaperTldrAndRating {
  tldr: string;
  stars: number;
  rating_reason: string;
}

export interface PaperLinks {
  arxiv_abs: string;
  arxiv_html?: string | null;
  arxiv_pdf?: string | null;
  project?: string | null;
  code?: string | null;
  weights?: string | null;
}

export interface PaperOpenSource {
  has_code: boolean;
  has_weights: boolean;
  has_project: boolean;
  status_note: string;
}

export interface PaperMetadata {
  title_en: string;
  title_zh: string;
  authors: string[];
  affiliations: string[];
  published_date: string;
  source_type: string;
  links: PaperLinks;
  open_source: PaperOpenSource;
}

export interface PaperMotivation {
  pain_points: string[];
  core_insight: string;
}

export interface PaperMethodology {
  overview: string;
  io_spec: string;
  training_mechanism: string;
  data_and_metrics: string;
}

export interface KeyFormula {
  name: string;
  latex: string;
  explanation: string;
}

export interface PaperFormulasAndAlgorithm {
  key_formulas: KeyFormula[];
  reward_or_loss_design: string;
  pseudocode?: string;
}

export interface PaperExperiments {
  simulators: string[];
  real_world_platforms: string[];
  hand_models: string[];
  baselines_comparison?: string[];
  key_quantitative_results: string;
  ablation_findings: string[];
}

export interface PaperLimitationsAndTakeaways {
  limitations: string[];
  dexterous_hand_takeaways: string[];
  abstract_en: string;
}

export interface PaperFigure {
  figure_id: string;
  role: 'pipeline' | 'teaser' | 'figure';
  url: string;
  caption: string;
}

export interface PaperDigestEntry {
  paper_uid: string;
  index_in_day: number;
  arxiv_id: string;
  section: SectionType;
  sub_category: string;
  tags: string[];
  is_backfill: boolean;
  key_figures?: PaperFigure[];
  tldr_and_rating: PaperTldrAndRating;
  metadata: PaperMetadata;
  motivation: PaperMotivation;
  methodology: PaperMethodology;
  formulas_and_algorithm: PaperFormulasAndAlgorithm;
  experiments: PaperExperiments;
  limitations_and_takeaways: PaperLimitationsAndTakeaways;
}

export interface DailyDigest {
  date: string;
  timezone: string;
  edition_type: EditionType;
  generated_at: string;
  trend_summary: string;
  section_notes: {
    dexterous_hands: string;
    expanded_embodied: string;
  };
  weekly_spotlight: WeeklySpotlight | null;
  papers: PaperDigestEntry[];
}

export interface FavoritePaperRecord {
  arxiv_id: string;
  origin_date: string;
  saved_at: string;
  paper: PaperDigestEntry;
}

export interface FavoritesCollection {
  updated_at: string;
  items: FavoritePaperRecord[];
}

export interface BridgeSettings {
  baseUrl: string;
  token: string;
}

export interface BridgeHealthResponse {
  ok: boolean;
  service?: string;
  cli_available?: boolean;
  cli_executable?: string | null;
  cli_version?: string | null;
  auth_required?: boolean;
  digest_running?: boolean;
}

export type BridgeConnectionState =
  | 'checking'
  | 'ready'
  | 'unauthorized'
  | 'offline';

export interface BridgeStatusSummary {
  state: BridgeConnectionState;
  health: BridgeHealthResponse | null;
  message: string;
}

export interface ChatMessage {
  id?: string | number;
  role: 'user' | 'assistant' | 'system';
  content: string;
  selected_quote?: string | null;
  created_at?: string;
  is_offline_search?: boolean;
}

export interface BridgeChatRequest {
  arxiv_id: string;
  paper_date: string;
  question: string;
  selected_quote: string;
  paper_digest: PaperDigestEntry;
  fetch_full_text: boolean;
  use_cli_session: boolean;
}

export interface BridgeChatDoneEvent {
  user_message?: ChatMessage;
  assistant_message?: ChatMessage;
  conversation_id?: string | null;
  usage?: Record<string, unknown> | null;
}

export interface BridgeDigestStatus {
  running?: boolean;
  status?: string;
  started_at?: string | null;
  finished_at?: string | null;
  last_exit_code?: number | null;
  last_output?: string | null;
  last_error?: string | null;
  target_date?: string | null;
  message?: string;
}

export interface OfflineSearchHit {
  moduleLabel: string;
  fieldLabel: string;
  snippet: string;
  score: number;
}
