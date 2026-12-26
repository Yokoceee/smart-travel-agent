import fs from "node:fs/promises";
import path from "node:path";
import { pathToFileURL } from "node:url";
import { FileBlob, Presentation, PresentationFile } from "@oai/artifact-tool";

const WORKSPACE = "E:/智能旅行助手";
const BUILD_DIR = path.join(WORKSPACE, ".presentation-build");
const FINAL_PPTX = path.join(WORKSPACE, "output", "智能旅行助手_四分钟项目汇报.pptx");
const SKILL_DIR =
  "C:/Users/10843/.codex/plugins/cache/openai-primary-runtime/presentations/26.1215.10148/skills/presentations";
const FONT = "Microsoft YaHei";

const { finalizePresentation, makeSpeakerNotesParagraphs } = await import(
  pathToFileURL(path.join(SKILL_DIR, "container_tools/artifact_tool_utils.mjs")).href
);
const { addSlideNumber, defineLayoutSlot, fillLayoutSlot } = await import(
  pathToFileURL(path.join(SKILL_DIR, "container_tools/native_layout_slots.mjs")).href
);

const C = {
  navy: "#0B1C2C",
  navy2: "#123047",
  ink: "#102A43",
  paper: "#F7F5EF",
  white: "#FFFFFF",
  teal: "#0F766E",
  tealLight: "#73D3C8",
  tealPale: "#DDF3EE",
  coral: "#D9654A",
  gold: "#E7B34C",
  muted: "#60758A",
  soft: "#AEBBC8",
  line: "#D7DEE5",
};

const noLine = { style: "solid", fill: "none", width: 0 };
const thinLine = { style: "solid", fill: C.line, width: 1 };

function addText(
  slide,
  {
    name,
    text,
    x,
    y,
    w,
    h,
    size,
    color = C.ink,
    bold = false,
    align = "left",
    valign = "top",
    fill = "none",
    line = noLine,
    insets = 0,
  }
) {
  const shape = slide.shapes.add({
    geometry: "textbox",
    name,
    position: { left: x, top: y, width: w, height: h },
    fill,
    line,
  });
  shape.text = text;
  shape.text.insets = insets;
  shape.text.style = {
    typeface: FONT,
    fontSize: `${size}pt`,
    bold,
    color,
    alignment: align,
    verticalAlignment: valign,
  };
  return shape;
}

function addNode(
  slide,
  { name, text, x, y, w, h, fill, color, line = noLine, size = 16 }
) {
  const shape = slide.shapes.add({
    geometry: "roundRect",
    name,
    position: { left: x, top: y, width: w, height: h },
    fill,
    line,
  });
  shape.text = text;
  shape.text.insets = 8;
  shape.text.style = {
    typeface: FONT,
    fontSize: `${size}pt`,
    bold: true,
    color,
    alignment: "center",
    verticalAlignment: "middle",
  };
  return shape;
}

function addRule(slide, { name, x, y, w, color = C.line, h = 1 }) {
  slide.shapes.add({
    geometry: "rect",
    name,
    position: { left: x, top: y, width: w, height: h },
    fill: color,
    line: noLine,
  });
}

function addNotes(slide, cues) {
  slide.speakerNotes.text = makeSpeakerNotesParagraphs({
    cues,
    sources: [
      "项目源代码与说明文档：https://github.com/Yokoceee/smart-travel-agent",
    ],
  });
  slide.speakerNotes.setVisible(true);
}

async function writeBlob(filePath, blob) {
  await fs.writeFile(filePath, new Uint8Array(await blob.arrayBuffer()));
}

async function renderDeck(presentation, outputDir) {
  await fs.mkdir(outputDir, { recursive: true });
  for (const [index, slide] of presentation.slides.items.entries()) {
    const stem = `slide-${String(index + 1).padStart(2, "0")}`;
    const png = await presentation.export({ slide, format: "png", scale: 1 });
    await writeBlob(path.join(outputDir, `${stem}.png`), png);
  }
}

const presentation = Presentation.create({
  slideSize: { width: 1280, height: 720 },
});

// Shared body layout: title, subtitle and native slide number.
const bodyMaster = presentation.masters.add("Body master");
const bodyLayout = presentation.layouts.add("Research project brief");
bodyLayout.setParentLayoutId(bodyMaster.id);

const titleSlot = defineLayoutSlot(bodyLayout, {
  name: "Title",
  type: "title",
  index: 0,
  position: { left: 72, top: 46, width: 1136, height: 54 },
  style: {
    typeface: FONT,
    fontSize: "28pt",
    bold: true,
    color: C.ink,
    alignment: "left",
    verticalAlignment: "top",
    insets: 0,
  },
});

const subtitleSlot = defineLayoutSlot(bodyLayout, {
  name: "Subtitle",
  type: "subtitle",
  index: 1,
  position: { left: 72, top: 108, width: 1136, height: 42 },
  style: {
    typeface: FONT,
    fontSize: "15pt",
    bold: false,
    color: C.muted,
    alignment: "left",
    verticalAlignment: "top",
    insets: 0,
  },
});

addSlideNumber(bodyMaster, {
  position: { left: 1200, top: 678, width: 28, height: 18 },
  style: {
    typeface: FONT,
    fontSize: "10pt",
    color: C.soft,
    alignment: "right",
  },
});

function addBodySlide(title, subtitle) {
  const slide = presentation.slides.add({ layoutId: bodyLayout.id });
  slide.background.fill = C.paper;
  fillLayoutSlot(slide, titleSlot, title);
  fillLayoutSlot(slide, subtitleSlot, subtitle);
  return slide;
}

// 01 — Cover
{
  const slide = presentation.slides.add();
  slide.background.fill = C.navy;

  addText(slide, {
    name: "Cover kicker",
    text: "研究方向与项目成果",
    x: 84,
    y: 104,
    w: 360,
    h: 26,
    size: 13,
    color: C.tealLight,
    bold: true,
  });
  addRule(slide, {
    name: "Cover accent rule",
    x: 84,
    y: 164,
    w: 92,
    color: C.coral,
    h: 4,
  });
  addText(slide, {
    name: "Title",
    text: "从多源数据到可靠行程",
    x: 84,
    y: 220,
    w: 640,
    h: 86,
    size: 40,
    color: C.white,
    bold: true,
  });
  addText(slide, {
    name: "Subtitle",
    text: "基于多 Agent 与 RAG 的国内旅行规划系统",
    x: 84,
    y: 330,
    w: 650,
    h: 48,
    size: 21,
    color: "#D7E4ED",
    bold: false,
  });
  addText(slide, {
    name: "Cover description",
    text: "将大模型的选择能力，组织为可检索、可验证、可修复的工作流",
    x: 84,
    y: 404,
    w: 610,
    h: 64,
    size: 16,
    color: C.soft,
  });
  addText(slide, {
    name: "Presenter",
    text: "汇报人  Yoko     2026.12",
    x: 84,
    y: 632,
    w: 360,
    h: 30,
    size: 12,
    color: "#91A6B8",
  });

  // Route motif: one continuous path, meaningful as the planning process.
  slide.shapes.add({
    geometry: "ellipse",
    name: "Cover halo",
    position: { left: 760, top: 108, width: 470, height: 470 },
    fill: "#12344A",
    line: noLine,
  });

  slide.shapes.add({
    geometry: "custom",
    name: "Planning route",
    position: { left: 705, top: 132, width: 520, height: 430 },
    fill: "none",
    line: { style: "solid", fill: C.coral, width: 5 },
    customPaths: [
      {
        width: 520,
        height: 430,
        commands: [
          { moveTo: { x: 0, y: 328 } },
          { cubicBezTo: { x1: 90, y1: 328, x2: 130, y2: 226, x: 232, y: 226 } },
          { cubicBezTo: { x1: 332, y1: 226, x2: 310, y2: 84, x: 420, y: 92 } },
          { cubicBezTo: { x1: 480, y1: 96, x2: 478, y2: 170, x: 516, y: 178 } },
        ],
      },
    ],
  });

  const routeNodes = [
    { x: 705, y: 460, label: "需求", dx: -12, dy: 42 },
    { x: 937, y: 358, label: "检索", dx: -8, dy: 42 },
    { x: 1125, y: 224, label: "编排", dx: -8, dy: -44 },
    { x: 1221, y: 310, label: "校验", dx: -42, dy: 42 },
  ];
  routeNodes.forEach((node, idx) => {
    slide.shapes.add({
      geometry: "ellipse",
      name: `Route node ${idx + 1}`,
      position: { left: node.x, top: node.y, width: 28, height: 28 },
      fill: idx === 3 ? C.gold : C.tealLight,
      line: { style: "solid", fill: C.navy, width: 4 },
    });
    addText(slide, {
      name: `Route label ${idx + 1}`,
      text: node.label,
      x: node.x + node.dx,
      y: node.y + node.dy,
      w: 60,
      h: 24,
      size: 11,
      color: "#B7CAD7",
      bold: true,
      align: "center",
    });
  });

  addNotes(slide, [
    "各位好，我是 Yoko。本次汇报聚焦大模型应用工程方向，介绍我完成的智能旅行规划系统。",
    "这个项目围绕多 Agent 协作、RAG 检索、MCP 工具接入和结果验证展开，目标是把大模型的生成能力转化为可运行、可检查的行程规划能力。",
  ]);
}

// 02 — Research problem
{
  const slide = addBodySlide(
    "研究问题：多源信息下如何稳定生成可行行程",
    "旅行规划同时涉及信息获取、约束满足与结果验证"
  );

  const rows = [
    ["01", "信息分散", "景点、酒店、天气与目的地资料来自不同接口"],
    ["02", "约束耦合", "日期、预算、时间与偏好相互影响"],
    ["03", "模型不稳", "幻觉、格式错误与工具异常会破坏结果"],
  ];
  rows.forEach(([num, head, desc], idx) => {
    const y = 205 + idx * 125;
    addText(slide, {
      name: `Problem number ${idx + 1}`,
      text: num,
      x: 74,
      y,
      w: 48,
      h: 28,
      size: 13,
      color: C.teal,
      bold: true,
    });
    addText(slide, {
      name: `Problem heading ${idx + 1}`,
      text: head,
      x: 132,
      y: y - 5,
      w: 480,
      h: 34,
      size: 20,
      color: C.ink,
      bold: true,
    });
    addText(slide, {
      name: `Problem detail ${idx + 1}`,
      text: desc,
      x: 132,
      y: y + 38,
      w: 520,
      h: 48,
      size: 15,
      color: C.muted,
    });
    if (idx < rows.length - 1) {
      addRule(slide, {
        name: `Problem separator ${idx + 1}`,
        x: 74,
        y: y + 103,
        w: 595,
      });
    }
  });

  slide.shapes.add({
    geometry: "roundRect",
    name: "Research question panel",
    position: { left: 738, top: 190, width: 470, height: 426 },
    fill: C.navy,
    line: noLine,
  });
  addText(slide, {
    name: "Question kicker",
    text: "核心研究问题",
    x: 780,
    y: 230,
    w: 280,
    h: 24,
    size: 12,
    color: C.tealLight,
    bold: true,
  });
  addText(slide, {
    name: "Question headline",
    text: "如何把模型生成\n纳入可验证、可修复\n的工作流？",
    x: 780,
    y: 278,
    w: 380,
    h: 150,
    size: 27,
    color: C.white,
    bold: true,
  });
  addRule(slide, {
    name: "Question divider",
    x: 780,
    y: 462,
    w: 386,
    color: C.navy2,
    h: 2,
  });
  const methods = [
    ["多 Agent 协作", 780, 493],
    ["RAG 检索", 994, 493],
    ["MCP 工具", 780, 550],
    ["Agent Trace", 994, 550],
  ];
  methods.forEach(([label, x, y], idx) => {
    slide.shapes.add({
      geometry: "rect",
      name: `Method square ${idx + 1}`,
      position: { left: x, top: y + 6, width: 8, height: 8 },
      fill: idx === 3 ? C.coral : C.tealLight,
      line: noLine,
    });
    addText(slide, {
      name: `Method ${idx + 1}`,
      text: label,
      x: x + 18,
      y,
      w: 170,
      h: 28,
      size: 13,
      color: "#D6E2EA",
      bold: true,
    });
  });

  addNotes(slide, [
    "旅行规划看似只是生成一份攻略，实际需要同时处理多源信息和多重约束。",
    "景点、酒店、天气与目的地资料分散在不同来源，日期、预算、时间与偏好又相互影响。更困难的是，大模型可能出现格式错误、工具调用失败或内容幻觉。",
    "因此，我把研究问题定义为：如何组织多 Agent、工具与知识检索，使模型输出经过验证，并在失败时能够修复。",
  ]);
}

// 03 — Architecture
{
  const slide = addBodySlide(
    "系统架构：并行检索汇聚到可验证的规划闭环",
    "LangGraph 负责状态编排，校验器与纠错 Agent 共同提升稳定性"
  );

  const intake = addNode(slide, {
    name: "Intake node",
    text: "需求解析",
    x: 72,
    y: 320,
    w: 150,
    h: 70,
    fill: C.navy,
    color: C.white,
  });
  const attraction = addNode(slide, {
    name: "Attraction agent",
    text: "景点 Agent",
    x: 292,
    y: 214,
    w: 176,
    h: 62,
    fill: C.tealPale,
    color: C.teal,
    line: { style: "solid", fill: "#A8DCD4", width: 1 },
  });
  const weather = addNode(slide, {
    name: "Weather agent",
    text: "天气 Agent",
    x: 292,
    y: 324,
    w: 176,
    h: 62,
    fill: C.tealPale,
    color: C.teal,
    line: { style: "solid", fill: "#A8DCD4", width: 1 },
  });
  const hotel = addNode(slide, {
    name: "Hotel agent",
    text: "住宿 Agent",
    x: 292,
    y: 434,
    w: 176,
    h: 62,
    fill: C.tealPale,
    color: C.teal,
    line: { style: "solid", fill: "#A8DCD4", width: 1 },
  });
  const planner = addNode(slide, {
    name: "Planning agent",
    text: "规划 Agent",
    x: 548,
    y: 320,
    w: 178,
    h: 70,
    fill: C.navy,
    color: C.white,
  });
  const verifier = addNode(slide, {
    name: "Verifier",
    text: "可行性校验器",
    x: 804,
    y: 320,
    w: 164,
    h: 70,
    fill: "#F7E7BC",
    color: "#76500D",
    line: { style: "solid", fill: "#D6B25A", width: 1 },
  });
  const finalize = addNode(slide, {
    name: "Finalize",
    text: "汇总输出",
    x: 1046,
    y: 320,
    w: 162,
    h: 70,
    fill: C.white,
    color: C.ink,
    line: thinLine,
  });
  const repair = addNode(slide, {
    name: "Repair agent",
    text: "纠错 Agent",
    x: 804,
    y: 512,
    w: 164,
    h: 70,
    fill: "#F8E4DC",
    color: C.coral,
    line: { style: "solid", fill: "#E7B6A7", width: 1 },
  });

  const flowLine = { style: "solid", fill: "#92A4B5", width: 2 };
  const repairLine = { style: "dashed", fill: C.coral, width: 2 };
  for (const target of [attraction, weather, hotel]) {
    slide.shapes.connect(intake, target, {
      kind: "elbow",
      fromSide: "right",
      toSide: "left",
      line: flowLine,
      tail: { type: "arrow", width: "sm", length: "sm" },
    });
    slide.shapes.connect(target, planner, {
      kind: "elbow",
      fromSide: "right",
      toSide: "left",
      line: flowLine,
      tail: { type: "arrow", width: "sm", length: "sm" },
    });
  }
  slide.shapes.connect(planner, verifier, {
    kind: "straight",
    fromSide: "right",
    toSide: "left",
    line: flowLine,
    tail: { type: "arrow", width: "sm", length: "sm" },
  });
  slide.shapes.connect(verifier, finalize, {
    kind: "straight",
    fromSide: "right",
    toSide: "left",
    line: flowLine,
    tail: { type: "arrow", width: "sm", length: "sm" },
  });
  slide.shapes.connect(verifier, repair, {
    kind: "straight",
    fromSide: "bottom",
    toSide: "top",
    line: repairLine,
    tail: { type: "arrow", width: "sm", length: "sm" },
  });
  slide.shapes.connect(repair, planner, {
    kind: "elbow",
    fromSide: "left",
    toSide: "bottom",
    line: repairLine,
    tail: { type: "arrow", width: "sm", length: "sm" },
  });

  addText(slide, {
    name: "Parallel label",
    text: "并行信息检索",
    x: 292,
    y: 178,
    w: 176,
    h: 24,
    size: 11,
    color: C.muted,
    bold: true,
    align: "center",
  });
  addText(slide, {
    name: "Pass label",
    text: "通过",
    x: 978,
    y: 292,
    w: 58,
    h: 22,
    size: 11,
    color: C.teal,
    bold: true,
    align: "center",
  });
  addText(slide, {
    name: "Repair label",
    text: "失败诊断与修复",
    x: 778,
    y: 474,
    w: 216,
    h: 24,
    size: 11,
    color: C.coral,
    bold: true,
    align: "center",
  });
  addText(slide, {
    name: "Checks caption",
    text: "校验维度：时间、预算、闭馆日、雨天户外活动、行程节奏",
    x: 72,
    y: 580,
    w: 650,
    h: 30,
    size: 13,
    color: C.muted,
  });
  addText(slide, {
    name: "Trace caption",
    text: "每一步写入 Agent Trace",
    x: 1008,
    y: 580,
    w: 200,
    h: 30,
    size: 13,
    color: C.teal,
    bold: true,
    align: "right",
  });

  addNotes(slide, [
    "系统使用 LangGraph 组织完整工作流。用户需求首先经过解析，随后景点、天气和住宿三个 Agent 并行获取信息，再汇聚到规划 Agent 生成逐日方案。",
    "方案不会直接输出，而是先进入确定性校验器。校验失败时，系统把结构化错误交给纠错 Agent，由它在重试、扩大检索、切换数据源、重排和降级之间选择修复策略。",
    "最终结果经过多轮反馈后输出，并将每一步写入 Agent Trace。",
  ]);
}

// 04 — Key design choices
{
  const slide = addBodySlide(
    "关键设计：模型判断、事实回填与验证修复",
    "四项工程机制构成系统的技术核心"
  );

  const rows = [
    [
      "01",
      "RAG 检索",
      "实时 API 提供动态事实，目的地知识库补充背景证据，检索片段注入规划上下文",
    ],
    [
      "02",
      "MCP 工具接入",
      "上层 @tool 统一工具描述，底层以 stdio 连接 MCP 服务，隔离协议与业务逻辑",
    ],
    [
      "03",
      "事实回填",
      "模型只选择候选 ID，名称、坐标和酒店报价由代码回填，压缩幻觉空间",
    ],
    [
      "04",
      "验证与修复",
      "校验器发现问题，纠错 Agent 在重试、切换数据源、重排与降级之间决策",
    ],
  ];
  rows.forEach(([num, head, desc], idx) => {
    const y = 188 + idx * 116;
    addText(slide, {
      name: `Design number ${idx + 1}`,
      text: num,
      x: 74,
      y: y + 3,
      w: 48,
      h: 24,
      size: 12,
      color: idx === 3 ? C.coral : C.teal,
      bold: true,
    });
    addText(slide, {
      name: `Design heading ${idx + 1}`,
      text: head,
      x: 136,
      y,
      w: 250,
      h: 36,
      size: 20,
      color: C.ink,
      bold: true,
    });
    addText(slide, {
      name: `Design detail ${idx + 1}`,
      text: desc,
      x: 394,
      y: y + 1,
      w: 760,
      h: 58,
      size: 15,
      color: C.muted,
    });
    if (idx < rows.length - 1) {
      addRule(slide, {
        name: `Design separator ${idx + 1}`,
        x: 74,
        y: y + 90,
        w: 1128,
      });
    }
  });

  addNotes(slide, [
    "在关键技术上有四项设计。第一，实时接口和目的地知识库共同构成 RAG 检索，前者保证价格、天气等动态事实，后者补充背景依据。",
    "第二，上层工具使用统一的 @tool 描述，底层通过 MCP stdio 与外部服务通信。",
    "第三，模型只负责选择候选 ID，名称、坐标和报价等事实由代码回填。",
    "第四，校验器把时间、预算、闭馆、天气和节奏问题反馈给纠错 Agent。模型负责判断，代码负责事实和边界。",
  ]);
}

// 05 — Outcomes
{
  const slide = addBodySlide(
    "研究成果：形成可运行、可验证、可追溯的系统闭环",
    "项目从单次生成扩展为具备检索、校验、修复与追踪能力的完整应用"
  );

  const metrics = [
    ["4", "协作 Agent"],
    ["5", "可行性校验规则"],
    ["76", "自动化测试"],
    ["1", "端到端闭环"],
  ];
  metrics.forEach(([value, label], idx) => {
    const x = 78 + idx * 294;
    addText(slide, {
      name: `Metric value ${idx + 1}`,
      text: value,
      x,
      y: 192,
      w: 220,
      h: 68,
      size: 42,
      color: idx === 3 ? C.coral : C.ink,
      bold: true,
    });
    addText(slide, {
      name: `Metric label ${idx + 1}`,
      text: label,
      x,
      y: 264,
      w: 230,
      h: 30,
      size: 14,
      color: C.muted,
    });
    if (idx < metrics.length - 1) {
      slide.shapes.add({
        geometry: "rect",
        name: `Metric separator ${idx + 1}`,
        position: { left: x + 255, top: 196, width: 1, height: 94 },
        fill: C.line,
        line: noLine,
      });
    }
  });

  slide.shapes.add({
    geometry: "roundRect",
    name: "Outputs band",
    position: { left: 72, top: 352, width: 1136, height: 258 },
    fill: C.navy,
    line: noLine,
  });
  addText(slide, {
    name: "Outputs kicker",
    text: "系统输出",
    x: 108,
    y: 388,
    w: 180,
    h: 26,
    size: 12,
    color: C.tealLight,
    bold: true,
  });
  addText(slide, {
    name: "Outputs list",
    text: "逐日行程、住宿建议、天气提示\n费用估算、校验报告、执行链路",
    x: 108,
    y: 432,
    w: 720,
    h: 112,
    size: 25,
    color: C.white,
    bold: true,
  });
  addText(slide, {
    name: "Trace statement",
    text: "Agent Trace\n记录工具调用、输入输出、状态与耗时",
    x: 842,
    y: 422,
    w: 310,
    h: 106,
    size: 15,
    color: "#C8D7E2",
  });

  addNotes(slide, [
    "目前项目已经形成端到端成果。系统包含四个协作 Agent，使用五类规则检查行程，并配套 76 个自动化测试。",
    "输出不仅包括逐日行程，还包括住宿建议、天气提示、费用估算与校验报告。",
    "Agent Trace 记录每个环节的工具调用、输入输出和耗时，使异常可以定位，也让整个多 Agent 流程可解释、可复盘。",
  ]);
}

// 06 — Conclusion and next steps
{
  const slide = addBodySlide(
    "总结：系统闭环已形成，下一步聚焦检索质量与效率",
    "项目已覆盖从需求理解到结果校验的完整链路"
  );

  const takeaways = [
    ["研究方向", "多约束规划中的大模型应用工程"],
    ["核心方法", "多 Agent 协作、RAG 与 MCP 工具编排"],
    ["项目成果", "可运行、可校验、可追踪的系统闭环"],
  ];
  takeaways.forEach(([label, value], idx) => {
    const y = 204 + idx * 122;
    addText(slide, {
      name: `Takeaway label ${idx + 1}`,
      text: label,
      x: 74,
      y,
      w: 130,
      h: 28,
      size: 12,
      color: C.teal,
      bold: true,
    });
    addText(slide, {
      name: `Takeaway value ${idx + 1}`,
      text: value,
      x: 214,
      y: y - 5,
      w: 450,
      h: 72,
      size: 20,
      color: C.ink,
      bold: idx === 2,
    });
    if (idx < takeaways.length - 1) {
      addRule(slide, {
        name: `Takeaway separator ${idx + 1}`,
        x: 74,
        y: y + 90,
        w: 590,
      });
    }
  });

  slide.shapes.add({
    geometry: "roundRect",
    name: "Next steps panel",
    position: { left: 742, top: 188, width: 466, height: 430 },
    fill: C.navy,
    line: noLine,
  });
  addText(slide, {
    name: "Next steps heading",
    text: "下一步工作",
    x: 786,
    y: 228,
    w: 220,
    h: 28,
    size: 13,
    color: C.tealLight,
    bold: true,
  });
  const nextSteps = [
    ["01", "扩充知识库与检索评测集"],
    ["02", "优化纠错策略、延迟与调用成本"],
    ["03", "完善部署与在线演示"],
  ];
  nextSteps.forEach(([num, text], idx) => {
    const y = 292 + idx * 94;
    addText(slide, {
      name: `Next step number ${idx + 1}`,
      text: num,
      x: 786,
      y,
      w: 42,
      h: 26,
      size: 12,
      color: idx === 1 ? C.coral : C.tealLight,
      bold: true,
    });
    addText(slide, {
      name: `Next step ${idx + 1}`,
      text,
      x: 842,
      y: y - 5,
      w: 350,
      h: 58,
      size: 18,
      color: C.white,
      bold: true,
    });
  });
  addText(slide, {
    name: "Closing",
    text: "汇报完毕  谢谢",
    x: 74,
    y: 584,
    w: 260,
    h: 34,
    size: 16,
    color: C.coral,
    bold: true,
  });

  addNotes(slide, [
    "总结来说，这个项目面向大模型应用工程，探索了多源信息整合和多约束规划下，如何通过多 Agent、RAG、MCP 与反馈修复，把模型生成能力变成可靠系统。",
    "下一步我会继续扩充知识库和评测集，优化纠错策略与调用成本，并完善部署与在线演示。我的汇报到这里，谢谢。",
  ]);
}

await renderDeck(presentation, path.join(BUILD_DIR, "renders"));

const candidatePath = path.join(BUILD_DIR, "candidate.pptx");
const candidate = await PresentationFile.exportPptx(presentation);
await candidate.save(candidatePath);

const requirements = {
  explicitTotalSlideCount: 6,
  layoutArgs: ["--validate-bullet-geometry"],
};

const fontPolicy = {
  basis: "design",
  families: [FONT],
};

const result = await finalizePresentation({
  ...requirements,
  workspaceDir: WORKSPACE,
  candidatePath,
  finalPath: FINAL_PPTX,
  pythonExecutable:
    "C:/Program Files/WindowsApps/OpenAI.CodexPrimaryRuntime.v26-1215-108-0_26.1215.108.0_x64__3k8sg7r9htsxt/dependencies/python/python.exe",
  integrityValidatorPath: path.join(
    SKILL_DIR,
    "container_tools/inspect_presentation_package_integrity.py"
  ),
  layoutValidatorPath: path.join(
    SKILL_DIR,
    "container_tools/inspect_presentation_layout_geometry.py"
  ),
  layoutArgs: [
    "--expected-slide-size-emu",
    "12192000,6858000",
    "--validate-bullet-geometry",
    ...(requirements.layoutArgs ?? []),
  ],
  requiredNativeTableOwnerSlides: [],
  fontPolicy,
  verifyArtifactToolImport: true,
  receiptPath: path.join(BUILD_DIR, "validation-receipt-v2.json"),
});

const finalDeck = await PresentationFile.importPptx(await FileBlob.load(FINAL_PPTX));
await renderDeck(finalDeck, path.join(BUILD_DIR, "final-renders"));

const notesCheck = finalDeck.slides.items.map((slide, idx) => ({
  slide: idx + 1,
  notesChars: slide.speakerNotes.text?.length ?? 0,
  notesPreview: slide.speakerNotes.text?.slice(0, 80) ?? "",
}));

console.log(
  JSON.stringify(
    {
      finalPath: FINAL_PPTX,
      slideCount: finalDeck.slides.items.length,
      validation: result,
      notesCheck,
    },
    null,
    2
  )
);
