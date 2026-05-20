# Resume Agent - HR 简历审查与筛选系统

基于 LangGraph + 通义千问 VL 的 AI 驱动简历审查与批量筛选平台。

通过多智能体协作，自动完成简历解析、风险审查、深度分析、批量筛选、人才库管理的全流程。

## 功能特性

- **单份审查**：AI 自动审查简历中的错别字、格式问题、逻辑漏洞、敏感信息泄露
- **批量筛选**：上传多份简历，按岗位、学历、技能等条件自动筛选
- **深度分析**：时间线断层检测、逻辑矛盾识别、AI 生成痕迹检测、信息密度热力图
- **人才库**：通过筛选的候选人自动归档，支持搜索、标签、备注、导出
- **面试追问指南**：根据审查结果自动生成面试追问问题
- **信件生成**：一键生成面试邀约信 / 感谢信（拒信）
- **Web 界面**：FastAPI 后端 + Vue 3 前端，可视化操作

## 环境要求

- Python 3.11+
- Conda（推荐）或 pip
- 通义千问 API Key（[申请地址](https://dashscope.console.aliyun.com/)）

## 安装步骤

### 1. 克隆项目

```bash
git clone https://github.com/<你的用户名>/resume-multiagent.git
cd resume-multiagent
```

### 2. 创建 Conda 环境并安装依赖

```bash
conda create -n resume-agent python=3.11 -y
conda activate resume-agent
pip install -r requirements.txt
```

### 3. 配置环境变量

复制示例配置文件并填入你的 API Key：

```bash
cp .env.example .env
```

编辑 `.env` 文件：

```
DASHSCOPE_API_KEY=sk-your-api-key-here
OUTLINE_MODEL=qwen-plus
REVIEWER_MODEL=qwen-vl-plus
MINIMAX_API_KEY=sk-your-minimax-api-key-here
```

> `.env` 文件已在 `.gitignore` 中，不会被提交到仓库。

## 启动项目

### 方式一：Web 服务模式（推荐）

启动后端服务，通过浏览器可视化操作：

```bash
conda activate resume-agent
uvicorn server.app:app --host 0.0.0.0 --port 8000 --reload
```

启动后浏览器访问 **http://localhost:8000** 即可使用。

### 方式二：CLI 命令行模式

直接通过命令行审查简历：

```bash
conda activate resume-agent
python main.py "简历文件.docx"
```

#### CLI 可选参数

| 参数 | 说明 |
|------|------|
| `-o, --output` | 输出目录（默认 `./output`） |
| `-c, --config` | 配置文件路径（默认 `config.yaml`） |
| `-v, --verbose` | 显示详细日志 |
| `--mode` | 审查模式（默认 `resume`） |
| `--serve` | 启动 Web 服务 |
| `--port` | Web 服务端口（默认 8000） |

#### 示例

```bash
# 审查单份简历
python main.py "张三_简历.docx"

# 启动 Web 服务
python main.py --serve

# 指定端口
python main.py --serve --port 8080
```

## 项目结构

```
resume-multiagent/
├── agents/                 # 智能体模块
│   ├── outline_agent.py    # 大纲生成
│   ├── creator_agent.py    # PPT 制作
│   ├── reviewer_agent.py   # 视觉审核
│   └── style_translator_agent.py
├── workflow/               # 工作流编排
├── server/                 # FastAPI 后端服务
│   ├── app.py              # 应用入口
│   ├── routes/             # API 路由（tasks / reviews / screening / talent_pool）
│   ├── models/             # 数据模型
│   └── services/           # 业务服务
├── static/                 # 前端静态文件（Vue 3 SPA）
├── utils/                  # 工具函数
├── output/                 # 审查结果输出目录
├── main.py                 # CLI 入口
├── config.yaml             # 项目配置
├── positions.yaml          # 预定义岗位模板
├── requirements.txt        # Python 依赖
├── Dockerfile              # Docker 镜像
├── docker-compose.yml      # Docker 编排
└── .env                    # 环境变量（需自行创建）
```

## 配置说明

主要配置项在 `config.yaml` 中：

```yaml
models:
  text:
    model: "qwen-plus"
    temperature: 0.7
  vision:
    model: "qwen-vl-plus"
    temperature: 0.3

review:
  score_threshold: 80
  dimensions: [...]

screening:
  max_workers: 5
```

---

## Docker 部署

### 推送项目到 GitHub

#### 1. 初始化 Git 仓库

```bash
cd resume-multiagent
git init
git add .
git commit -m "init: resume-multiagent 项目初始化"
```

#### 2. 在 GitHub 创建仓库

- 打开 https://github.com/new
- 仓库名填 `resume-multiagent`（或你喜欢的名字）
- **不要**勾选 "Add a README" / ".gitignore" / "License"
- 点击 **Create repository**

#### 3. 推送代码

```bash
# 把 <你的用户名> 替换成你的 GitHub 用户名
git remote add origin https://github.com/<你的用户名>/resume-multiagent.git
git branch -M main
git push -u origin main
```

### 在 Linux 服务器上拉取并运行

#### 1. SSH 登录服务器并安装 Docker

```bash
# Ubuntu/Debian
sudo apt-get update
sudo apt-get install -y docker.io docker-compose-plugin

# CentOS/RHEL
sudo yum install -y docker docker-compose-plugin
sudo systemctl start docker && sudo systemctl enable docker
```

#### 2. 拉取项目

```bash
git clone https://github.com/<你的用户名>/resume-multiagent.git
cd resume-multiagent
```

#### 3. 配置环境变量

```bash
cp .env.example .env
```

编辑 `.env`，填入你的 API Key：

```
DASHSCOPE_API_KEY=sk-your-real-key
OUTLINE_MODEL=qwen-plus
REVIEWER_MODEL=qwen-vl-plus
MINIMAX_API_KEY=sk-your-real-key
```

#### 4. 一键启动

```bash
docker compose up -d --build
```

> Docker 镜像内置了 Redis + Celery Worker + Uvicorn，无需额外安装任何服务。

#### 5. 验证

```bash
# 检查容器状态
docker compose ps

# 查看日志
docker compose logs -f

# 测试访问
curl http://localhost:8000/
```

浏览器打开 **http://\<服务器IP\>:8000** 即可使用。

#### 6. 常用运维命令

```bash
# 停止服务
docker compose down

# 重新构建并启动
docker compose up -d --build

# 查看实时日志
docker compose logs -f resume-agent

# 进入容器调试
docker compose exec resume-agent bash
```

### 手动 Docker 构建（可选）

如果不使用 docker compose，也可以手动操作：

```bash
# 构建镜像
docker build -t resume-agent .

# 运行容器
docker run -d \
  --name resume-agent \
  -p 8000:8000 \
  -v $(pwd)/data:/app/data \
  -v $(pwd)/output:/app/output \
  --env-file .env \
  resume-agent
```

代码更新后重新构建：

```bash
docker stop resume-agent && docker rm resume-agent
docker build -t resume-agent .
docker run -d --name resume-agent -p 8000:8000 --env-file .env resume-agent
```

---

## 常见问题

**Q: 启动报错 `ModuleNotFoundError`**
确保已激活 conda 环境：`conda activate resume-agent`

**Q: API 调用失败**
检查 `.env` 文件中的 `DASHSCOPE_API_KEY` 是否正确配置。

**Q: 端口 8000 被占用**
更换端口启动：`uvicorn server.app:app --host 0.0.0.0 --port 8080 --reload`

**Q: Docker 构建缓慢**
Dockerfile 已配置清华 PyPI 镜像源和腾讯云 apt 源，国内构建速度正常。首次构建需下载依赖，后续利用缓存层会很快。
