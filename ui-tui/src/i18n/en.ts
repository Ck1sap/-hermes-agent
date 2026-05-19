import type { TUITranslations } from './types.js';

export const en: TUITranslations = {
  session: {
    available_tools: 'Available Tools',
    available_skills: 'Available Skills',
    system_prompt: 'System Prompt',
    mcp_servers: 'MCP Servers',
    scanning_skills: 'scanning skills',
    no_system_prompt: 'No system prompt loaded.',
    more_categories: 'and {count} more categories…',
    more_toolsets: 'and {count} more toolsets…',
    tools_count: '{count} tools',
    skills_count: '{count} skills',
    help_commands: '/help for commands',
    behind: '! {count} {commits} behind',
    to_update: 'to update',
  },
  thinking: {
    thinking: 'Thinking',
    tool_calls: 'Tool calls',
    progress: 'Progress',
    spawned: 'Spawned',
    delegate_task: 'Delegate Task',
    spawn_tree: 'Spawn tree',
    activity: 'Activity',
  },
  prompts: {
    always_allow: 'Always allow',
    allow_once: 'Allow once',
    allow_session: 'Allow this session',
  },
  agents: {
    budget: 'Budget',
    tool_calls: 'Tool calls',
    output: 'Output',
    progress: 'Progress',
    summary: 'Summary',
    last_turn: 'Last turn',
    files: 'Files',
  },
  branding: {
    nous_research: 'Nous Research',
    messenger: 'Messenger of the Digital Gods',
  },
};
