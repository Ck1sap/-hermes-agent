import type { TUITranslations } from './types.js';

export const zh: TUITranslations = {
  session: {
    available_tools: '可用工具',
    available_skills: '可用技能',
    system_prompt: '系统提示',
    mcp_servers: 'MCP 服务器',
    scanning_skills: '扫描技能中',
    no_system_prompt: '未加载系统提示。',
    more_categories: '还有 {count} 个类别…',
    more_toolsets: '还有 {count} 个工具集…',
    tools_count: '{count} 个工具',
    skills_count: '{count} 个技能',
    help_commands: '/help 查看命令',
    behind: '！落后 {count} 个{commits}，',
    to_update: '运行更新',
  },
  thinking: {
    thinking: '思考中',
    tool_calls: '工具调用',
    progress: '进度',
    spawned: '已生成',
    delegate_task: '委托任务',
    spawn_tree: '生成树',
    activity: '活动',
  },
  prompts: {
    always_allow: '总是允许',
    allow_once: '允许一次',
    allow_session: '本次会话允许',
  },
  agents: {
    budget: '预算',
    tool_calls: '工具调用',
    output: '输出',
    progress: '进度',
    summary: '摘要',
    last_turn: '上一轮',
    files: '文件',
  },
  branding: {
    nous_research: 'Nous Research',
    messenger: '数字之神信使',
  },
};
