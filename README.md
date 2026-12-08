# AB 测试 icon 报告生成器

> AB-test icon report generator: turns a Google Play Console store-listing experiment screenshot into a scored Word report. Local OCR first, optional OpenAI-compatible vision model (e.g. Grok) as fallback.

根据 Google Play Console「商店 listing 实验」截图，自动裁剪原始 icon 与测试 icon（1 个或 2 个），读取 Performance 区间条两侧百分数，按既定算法算分并填充 Word 模板。

## 目录结构

```text
abtest-icon-report/
├── app.py                 # FastAPI 入口（默认监听 127.0.0.1:8765）
├── config.py              # 集中配置，读写 .env（权限 600）
├── requirements.txt       # Python 依赖
├── .env.example           # 环境变量示例（实际配置保存在 .env，已加入 .gitignore）
├── core/
│   ├── scoring.py         # 算法 1 (x)、算法 2 (y)、结论规则（Decimal 精确计算）
│   ├── docgen.py          # Word 模板填充与文件名生成
│   └── report.py          # 完整生成流程：裁图、生成 docx、写 assets/ 与 history.csv
├── recognizers/
│   ├── __init__.py        # 识别调度（local / ai / local_then_ai）
│   ├── base.py            # 统一数据结构 Recognition 与校验规则
│   ├── local.py           # 本地识别：连通块检测 icon + macOS Vision (ocrmac) 读数
│   └── ai.py              # AI 视觉识别：OpenAI 兼容 Chat Completions 接口
├── static/
│   ├── index.html         # 中文单页前端（主流程 + 设置页 + 历史记录）
│   ├── login.html         # 密码登录页
│   ├── app.js             # 原生 JS（上传/粘贴/拖拽、画布框编辑、实时算分、一键复制）
│   └── style.css          # 响应式样式（兼容手机浏览器）
├── templates/             # 放你自己的 Word 模板 template.docx（仓库不含）
└── output/                # 生成结果（自动创建，已忽略）
```

## 快速启动

要求：macOS（本地 OCR 依赖 macOS Vision）、Python 3.11+。

```bash
git clone https://github.com/zane-hong/abtest-icon-report.git
cd abtest-icon-report
cp .env.example .env   # 按需修改

# 1. 创建虚拟环境并安装依赖
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 2. 启动服务（默认 http://127.0.0.1:8765）
.venv/bin/python app.py
```

把你的 Word 报告模板放到 `templates/template.docx`。

## 配置说明

配置集中在 `config.py` 和 `.env`（优先级：进程环境变量 > `.env` > `config.py` 默认值）。

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `HOST` | `127.0.0.1` | 监听地址（只监听本机，对外通过反向代理/隧道暴露） |
| `PORT` | `8765` | 监听端口 |
| `OUTPUT_DIR` | `./output` | Word、assets、history.csv 输出目录（不存在会自动创建） |
| `TEMPLATE_PATH` | `templates/template.docx` | Word 模板路径 |
| `ICON_WIDTH_CM` | `2.2` | Word 中 icon 图片宽度（cm） |
| `SCREENSHOT_WIDTH_CM` | `12` | Word 中完整截图宽度（cm） |
| `MAX_UPLOAD_MB` | `20` | 上传图片大小上限（MB） |
| `RECOGNIZE_MODE` | `local_then_ai` | `local` / `ai` / `local_then_ai` |
| `AI_TIMEOUT_SECONDS` | `60` | AI 接口请求超时（秒） |
| `APP_PASSWORD` | 空（不启用） | 公网部署务必设置登录密码，存在 `.env` 中 |

修改方式：
- 常规项（识别模式、图片尺寸、上传上限、AI 接口）可直接在网页「设置」页修改并自动写回 `.env`（权限 600）。
- `HOST`、`PORT`、`OUTPUT_DIR`、`APP_PASSWORD` 在 `.env` 中配置后重启服务生效。

## 配置 AI 接口

1. 打开网页顶部 **「设置」** 标签页。
2. 在「AI 接口」区域填写：
   - **名称**：便于区分多套配置（如 `Gemini`、`Qwen-VL`）。
   - **接口地址 Base URL**：OpenAI 兼容地址，例如 `https://api.openai.com/v1`、`https://generativelanguage.googleapis.com/v1beta/openai`、`https://dashscope.aliyuncs.com/compatible-mode/v1` 或中转站地址。
   - **模型名**：支持视觉输入（看图）的模型，如 `gpt-4o-mini`、`gemini-2.5-flash`、`qwen-vl-max` 等。
   - **API Key**：仅保存在服务器 `.env`（权限 600），不返回给前端，页面仅显示末 4 位；编辑时留空表示不修改。
3. 点击 **「保存配置」**，勾选要启用的配置，点击 **「测试连接」**（需要在 `sample/sample_screenshot.png` 放一张自己的实验截图用于验证）。

> 注意：使用 `ai` 模式或在 `local_then_ai` 触发兜底时，截图会发送给第三方模型服务商。如不希望截图出本机，请将识别模式设为 `local`。

## 算法

- 算法 1：`x = 100 + (L + R) / 2`，L、R 为 Performance 区间两端百分数；x 最大的 icon 为结论。
- 算法 2：`y = L + R`，只在网页显示，可一键复制。
- 结果四舍五入保留两位小数。

## License

MIT
