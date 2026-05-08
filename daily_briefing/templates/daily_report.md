# 每日技术洞察 - {{ date }}

## 摘要

今日共处理 **{{ total_posts }}** 篇内容，其中 **{{ analyzed_count }}** 篇通过初筛并完成深度分析。

覆盖领域: {% for domain in domains %}{{ domain }}{% if not loop.last %} / {% endif %}{% endfor %}

覆盖来源: {% for source in sources %}{{ source }}{% if not loop.last %} / {% endif %}{% endfor %}

---

## 高价值内容

{% for item in high_value_items %}
### {{ loop.index }}. [{{ item.title }}]({{ item.url }})

- **来源**: {{ item.source }} | **领域**: {{ item.domain }}
- **价值评分**: {{ item.value_score }}/10
- **核心发现**: {{ item.summary }}
- **技术标签**: {% for tag in item.tech_tags %}`{{ tag }}` {% endfor %}

- **完整分析**: [查看详情]({{ item.report_path }})

{% endfor %}

{% if medium_value_items %}
---

## 中等价值内容

{% for item in medium_value_items %}
### {{ loop.index }}. [{{ item.title }}]({{ item.url }})

- **来源**: {{ item.source }} | **领域**: {{ item.domain }}
- **价值评分**: {{ item.value_score }}/10
- **核心发现**: {{ item.summary }}

{% endfor %}
{% endif %}

---

## 今日趋势观察

{{ trend_summary }}

---

## 统计

| 指标 | 数值 |
|------|------|
| 抓取总数 | {{ total_posts }} |
| 通过初筛 | {{ filtered_count }} |
| 完成深度分析 | {{ analyzed_count }} |
| 高价值 | {{ high_value_items | length }} |
| 中价值 | {{ medium_value_items | length }} |

---
*生成时间: {{ generated_at }}*
