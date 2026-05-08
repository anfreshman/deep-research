# 深度分析: {{ post.title }}

| 属性 | 值 |
|------|-----|
| 来源 | {{ post.source }} |
| URL | {{ post.url }} |
| 发布时间 | {{ post.published_at }} |
| 领域 | {{ domain }} |
| 价值评分 | {{ value_score }}/10 |

## 核心摘要

{{ summary }}

## 技术要点

{% for point in key_findings %}
- {{ point }}
{% endfor %}

## 深度分析报告

{{ full_report }}

## 技术标签

{% for tag in tech_tags %}
`{{ tag }}` {% endfor %}

---
*分析时间: {{ analyzed_at }}*
