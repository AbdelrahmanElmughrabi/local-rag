# Glossary

The shared language for the local RAG app: what the user's knowledge is made of, how it is searched, and how answers are presented. Use these words in code, docs and UI.

## Knowledge

**Vault**:
An Obsidian folder the user has registered as a place the app reads **Notes** from, with an editable name (default: folder name) and one-line description.
_Avoid_: folder, source, library

**Note**:
One Markdown, PDF or text file inside a **Vault**, identified by its path relative to that **Vault**.
_Avoid_: document, file, page

**Chunk**:
A contiguous piece of a **Note**, bounded by its heading structure; the unit that gets searched and cited.
_Avoid_: passage, segment, snippet

**Index**:
The searchable store of **Chunks** built from the registered **Vaults** with one embedding model.
_Avoid_: database, collection, knowledge base

## Asking

**Conversation**:
An ordered series of **Questions** and **Answers** between the user and the assistant.
_Avoid_: chat, thread, session

**Question**:
One message from the user within a **Conversation**.
_Avoid_: query, prompt

**Answer**:
The assistant's reply to a **Question**, together with its **Citations**.
_Avoid_: response, completion

**Citation**:
A reference from an **Answer** to a **Chunk** it relies on, shown as **Note** + heading.
_Avoid_: source, reference

**Scope**:
The set of **Vaults** a **Question** is allowed to search.
_Avoid_: filter, context

**Filters**:
The tags, folders and dates that narrow a **Question** inside its **Scope**.
_Avoid_: facets, query options

## Surfaces

**Main view**:
The full-size chat interface, in a browser tab or app window.
_Avoid_: expanded view, full app

**Companion**:
A small, always-available window for quick **Questions** that can open the current **Conversation** in the **Main view**.
_Avoid_: widget, mini chat, overlay
