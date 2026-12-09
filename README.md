# ReviewLens

AI-powered customer feedback analytics platform that helps product teams
discover customer problems, track emerging issues, and prioritize product
improvements.

## Overview

ReviewLens transforms unstructured customer feedback into structured,
actionable insights using Natural Language Processing (NLP), machine
learning, and Large Language Models (LLMs).

Instead of manually reading hundreds of reviews, product teams can
automatically identify recurring problems, understand their scale,
and track how customer sentiment changes over time.

## Problem

Digital products generate large volumes of customer feedback through
app stores, support tickets, surveys, and other channels.

Analyzing this feedback manually creates several challenges:

- Reviewing large volumes of feedback is time-consuming.
- Similar complaints are expressed in different ways.
- Recurring problems remain hidden among individual reviews.
- Emerging issues are often detected too late.
- Product teams struggle to prioritize improvements based on feedback.

Traditional sentiment analysis identifies whether feedback is positive
or negative, but does not necessarily explain what needs to be improved.

## Solution

ReviewLens automatically analyzes customer feedback, identifies
semantically similar complaints, groups them into meaningful topics,
and presents the results through an analytical dashboard.

The platform helps answer key product questions:

- What problems do customers experience most frequently?
- Which issues are becoming more common?
- What do customers like and dislike about the product?
- What improvements should the product team investigate first?
- Which customer reviews support these findings?

## Key Features

### Automated Issue Discovery

Identify recurring customer problems without predefined categories
using semantic embeddings and text clustering.

### Feedback Summarization

Generate concise descriptions of customer problems using LLMs,
supported by references to original reviews.

### Sentiment and Aspect Analysis

Analyze customer sentiment toward specific product features
rather than assigning a single sentiment score to an entire review.

### Issue Prioritization

Rank detected problems based on their frequency, severity,
and dynamics over time.

### Emerging Issue Detection

Identify unusual increases in complaints and discover newly
emerging problems.

### Analytics Dashboard

Explore feedback topics, sentiment distributions, issue trends,
and original customer reviews through an interactive interface.

## Target Audience

- Product managers
- Customer experience teams
- Mobile application developers
- SaaS companies
- Product and business analysts

The initial target audience is small and medium-sized digital product
teams that receive substantial customer feedback but lack dedicated
resources for its systematic analysis.

## How It Works

1. The user uploads a dataset containing customer feedback.
2. The system preprocesses and vectorizes the text.
3. Semantically similar reviews are grouped into clusters.
4. NLP models and LLMs identify and describe recurring issues.
5. The system analyzes issue frequency, sentiment, and temporal trends.
6. Results are presented through an interactive analytics dashboard.

## Machine Learning Approach

The project explores several machine learning and NLP techniques:

- Text embeddings and semantic similarity
- Unsupervised text clustering
- Topic modeling
- Aspect-based sentiment analysis
- Anomaly detection
- LLM-based summarization
- Semantic search and retrieval

Different approaches will be evaluated against baseline methods
to measure their effectiveness, accuracy, and computational cost.

## MVP Scope

The initial MVP will focus on three core capabilities:

- Customer feedback import from CSV files.
- Automatic discovery and summarization of recurring product issues.
- Interactive visualization of identified problems and their distribution.

Future versions may include automated data collection, integrations
with external feedback sources, emerging issue notifications,
and continuous feedback monitoring.

## Business Model

ReviewLens is designed as a B2B SaaS product with a subscription-based
business model.

Pricing may depend on the volume of processed feedback,
the number of monitored products, and available analytical features.

The primary business value is reducing manual analysis costs
and enabling faster, evidence-based product decisions.

## Project Goals

- Validate the demand for automated customer feedback analytics.
- Build a functional MVP using modern AI and ML technologies.
- Evaluate different approaches to customer feedback analysis.
- Transform unstructured feedback into actionable product insights.

## Project Status

Early-stage development.

The project is being developed as part of the
"Rapid MVP Development with AI" course at HSE University.