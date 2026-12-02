import type { Locale } from './index'

// API errors also come from older servers, provider streams, and the browser.
// Match known diagnostics at display time so an open notice follows the locale.
const diagnostics = [
  ['网络连接失败，请重试。', 'Failed to fetch'],
  ['无法连接服务器。', 'Load failed'],
  ['未找到。', 'Not Found'],
  ['此字段为必填项。', 'Field required'],
  ['请输入有效的整数。', 'Input should be a valid integer'],
  ['请输入有效的字符串。', 'Input should be a valid string'],
  ['请输入至少 {count} 个字符。', 'String should have at least {count} character'],
  ['请输入至少 {count} 个字符。', 'String should have at least {count} characters'],
  ['字符串不能超过 {count} 个字符。', 'String should have at most {count} characters'],
  ['请求失败（HTTP {status}）', 'Request failed (HTTP {status})'],
  ['未收到模型响应。', 'The model returned no response.'],
  ['生成失败。', 'Generation failed.'],
  ['生成中断，请重试。', 'Generation was interrupted. Please try again.'],
  ['请在设置中选择服务商及对应角色的模型。', 'Choose a provider and a model for this task in Settings.'],
  ['请在设置中配置服务商、有效 API Key 和对应角色的模型。', 'Configure a provider, a valid API key, and a model for this task in Settings.'],
  ['请在设置中为新的服务商地址重新输入 API Key。', 'Re-enter the API key for the new provider URL in Settings.'],
  ['请在设置中选择支持图像输入的视觉模型。', 'Choose a model that supports images in Settings.'],
  ['请在设置中填写此服务商的 API Key。', 'Enter an API key for this provider in Settings.'],
  ['服务商地址无效。', 'Invalid provider base URL'],
  ['服务商地址必须使用 HTTP 或 HTTPS。', 'Expected an HTTP(S) provider base URL'],
  ['每个服务商的 ID 必须唯一。', 'Provider IDs must be unique'],
  ['请选择要翻译的文本或截图。', 'Select text or a crop to translate'],
  ['模型返回的流式响应出错。', 'Model provider reported a streaming error'],
  ['模型返回的文本无效。', 'Model provider returned invalid text'],
  ['模型响应中断（{reason}）。', 'The model stopped before completing its response ({reason})'],
  ['模型服务返回 HTTP {status}，请检查设置。', 'Model provider returned HTTP {status}. Check Settings.'],
  ['模型响应无效或中断，请检查服务商设置和网络连接。', 'Invalid or interrupted model response. Check provider settings and connectivity.'],
  ['模型连接已结束，未收到完整回复。', 'Model stream ended without a complete text response'],
  ["技能“{skill}”无法用于此任务（{role}）。", "Skill '{skill}' is unavailable for role '{role}'."],
  ['Codex CLI 报错，请检查本机登录状态和模型设置。', 'Codex CLI reported an error. Check local login and model settings.'],
  ['找不到本机 {name} CLI，请先安装并登录，或设置 {variable}。', 'Install {name} CLI and sign in, or set {variable}.'],
  ['{variable} 指向的 {name} CLI 不可执行。', 'The {name} CLI configured by {variable} is not executable.'],
  ['本机环境变量过大，{name} CLI 可用参数空间不足。', 'The local environment is too large to pass arguments to {name} CLI.'],
  ['{name} CLI 需要非空提示词。', '{name} CLI requires a nonempty prompt.'],
  ['{name} CLI 仅支持文本输入，请选择支持图像输入的模型。', '{name} CLI only accepts text. Choose a model that supports images.'],
  ['{name} CLI 未返回文本。', '{name} CLI returned no text.'],
  ['{name} CLI 请求超时。', '{name} CLI timed out.'],
  ['{name} CLI 无法启动或输出格式无效。', '{name} CLI failed to start or returned invalid output.'],
  ['{name} CLI 调用失败（退出码 {code}）。请检查本机登录状态和模型 ID。', '{name} CLI failed (exit code {code}). Check your local login and model ID.'],
  ['{name} CLI 调用失败（退出码 {code}）。{detail}', '{name} CLI failed (exit code {code}). {detail}'],
  ['找不到此文件夹。', 'Folder not found.'],
  ['稍后读是内置文件夹。', 'Read later is a built-in folder.'],
  ['不能将文件夹移入自身或其子文件夹。', 'A folder cannot be moved into itself or a subfolder.'],
  ['文件夹最多支持四层。', 'Folders can be nested up to four levels deep.'],
  ['请输入文件夹名称。', 'Enter a folder name.'],
  ['同级文件夹名称已存在。', 'A folder with this name already exists at this level.'],
  ['未找到论文。', 'Paper not found'],
  ['论文或批注 ID 无效。', 'Invalid paper or annotation ID'],
  ['页码超出论文范围。', 'Page is outside this paper'],
  ['未找到批注。', 'Annotation not found'],
  ['未找到译文。', 'Translation not found'],
  ['未找到截图。', 'Crop not found'],
  ['未找到截图文件。', 'Crop image not found'],
  ['所选截图不属于这篇论文。', 'Selected crop does not belong to this paper'],
  ['所选截图已不可用。', 'A selected screenshot is no longer available'],
  ['需要以 %PDF- 开头的 PDF 文件。', 'Expected a PDF beginning with %PDF-'],
  ['请选择至少一页、未加密的 PDF。', 'An unlocked PDF with at least one page is required'],
  ['无法读取此 PDF。', 'Could not read this PDF'],
  ['需要 PNG 格式的截图。', 'Expected a PNG crop'],
  ['需要本地 PNG 截图。', 'Expected a local PNG crop'],
  ['无法解码此 PNG 截图。', 'Could not decode this PNG crop'],
  ['PNG 图像编码无效。', 'Invalid base64 PNG'],
  ['请输入有效的 arXiv ID 或 arXiv/alphaXiv 论文链接。', 'Enter a valid arXiv ID or arXiv/alphaXiv paper URL'],
  ['在 arXiv 上未找到此论文。', 'Paper not found on arXiv'],
  ['无法从 arXiv 下载论文。', 'Unable to download the paper from arXiv'],
  ['需要公开可访问的 HTTP(S) PDF 链接。', 'Expected a public HTTP(S) PDF URL'],
  ['PDF 链接的端口无效。', 'Invalid PDF URL port'],
  ['PDF 链接必须指向公网 IP 地址。', 'The PDF URL must resolve to a public IP address'],
  ['PDF 超过 50 MB 限制。', 'PDF exceeds the 50 MB limit'],
  ['PDF 链接重定向次数过多。', 'Too many PDF redirects'],
  ['PDF 链接无效。', 'Invalid PDF URL'],
  ['无法下载此 PDF。', 'Unable to download this PDF'],
  ['请输入检索词，并按先后顺序填写年份范围。', 'Enter a query and an ordered year range'],
  ['所选时间范围的日期无效。', 'Invalid date for the selected period'],
  ['封面链接无效。', 'Invalid cover URL'],
  ['封面不可用。', 'Cover unavailable'],
  ['需要封面链接或有效的 arXiv ID。', 'A cover URL or valid arXiv ID is required'],
  ['封面图片过大。', 'Cover too large'],
  ['网络连接失败，暂时无法获取论文。', 'Paper feed unavailable (connection unavailable).'],
  ['论文来源响应无效，暂时无法获取论文。', 'Paper feed unavailable (invalid feed response).'],
  ['暂时无法获取论文（HTTP {status}）。', 'Paper feed unavailable (HTTP {status}).'],
  ['请输入知识库节点令牌或 /wiki/ 链接。', 'Enter a Wiki node token or /wiki/ URL'],
  ['lark-cli 返回的知识库节点信息不完整。', 'lark-cli returned incomplete Wiki node information'],
  ['未找到 lark-cli。请安装或设置 OPENXIV_LARK_CLI。', 'lark-cli is unavailable. Install it or set OPENXIV_LARK_CLI.'],
  ['无法运行 lark-cli，请检查本机安装。', 'lark-cli is unavailable. Check your local installation.'],
  ['lark-cli 未完成 {action}。请先查看飞书 / Lark，再重试。', 'Could not complete lark-cli {action}. Check Lark / Feishu before retrying.'],
  ['lark-cli {action} 失败，请检查登录状态和目标权限。', 'lark-cli {action} failed. Check user login and target permissions.'],
  ['未收到文档 ID 或链接，请先查看飞书 / Lark，再重试。', 'Missing document ID or URL in creation response. Check Lark / Feishu before retrying.'],
] as const

const exact = { zh: new Map<string, string>(), en: new Map<string, string>() }
const patterns: Record<Locale, { pattern: RegExp; target: string }[]> = { zh: [], en: [] }
for (const [zh, en] of diagnostics) {
  for (const locale of ['zh', 'en'] as const) {
    const [source, target] = locale === 'en' ? [zh, en] : [en, zh]
    if (!source.includes('{')) {
      exact[locale].set(source, target)
      continue
    }
    const pattern = source.split(/(\{\w+\})/).map(part => part.startsWith('{')
      ? '(?<' + part.slice(1, -1) + '>.+?)'
      : part.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('')
    patterns[locale].push({ pattern: new RegExp('^' + pattern + '$'), target })
  }
}

export function localizeError(message: string, locale: Locale): string {
  // FastAPI validation details include a field path and may span several fields.
  if (message.includes('\n')) return message.split('\n').map(line => localizeError(line, locale)).join('\n')
  const field = /^([\w.-]+) · (.+)$/.exec(message)
  if (field) return field[1] + ' · ' + localizeError(field[2], locale)
  if (message.startsWith('Value error, ')) return localizeError(message.slice('Value error, '.length), locale)
  // Older lark-cli responses use a single brand name in these diagnostics.
  message = message.replace('Check Feishu before retrying.', 'Check Lark / Feishu before retrying.')
    .replace('请先查看飞书，再重试。', '请先查看飞书 / Lark，再重试。')
  const translated = exact[locale].get(message)
  if (translated) return translated
  for (const { pattern, target } of patterns[locale]) {
    const match = pattern.exec(message)
    if (match) return target.replace(/\{(\w+)\}/g, (_, name) => match.groups![name])
  }
  return message
}
