// TUI i18n type definitions
export type Locale = 'en' | 'zh' | 'zh-hant' | 'ja' | 'de' | 'es' | 'fr' | 'ko';

export interface TUITranslations {
  // Session panel
  session: {
    available_tools: string;
    available_skills: string;
    system_prompt: string;
    mcp_servers: string;
    scanning_skills: string;
    no_system_prompt: string;
    more_categories: string;
    more_toolsets: string;
    tools_count: string;
    skills_count: string;
    help_commands: string;
    behind: string;
    to_update: string;
  };

  // Thinking panel
  thinking: {
    thinking: string;
    tool_calls: string;
    progress: string;
    spawned: string;
    delegate_task: string;
    spawn_tree: string;
    activity: string;
  };

  // Prompts
  prompts: {
    always_allow: string;
    allow_once: string;
    allow_session: string;
  };

  // Agents overlay
  agents: {
    budget: string;
    tool_calls: string;
    output: string;
    progress: string;
    summary: string;
    last_turn: string;
    files: string;
  };

  // Branding
  branding: {
    nous_research: string;
    messenger: string;
  };
}
