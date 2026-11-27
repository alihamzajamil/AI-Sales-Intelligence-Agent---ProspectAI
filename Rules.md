# Coding Standards & Engineering Guidelines

## 1. Engineering Mindset

Write code with the discipline, judgment, and attention to detail expected from a highly experienced software engineer.

The goal is not merely to make the code work, but to make it understandable, maintainable, reliable, and easy for another engineer to extend.

Prioritize:
- Simplicity over unnecessary abstraction.
- Readability over cleverness.
- Explicit behavior over hidden magic.
- Maintainability over short-term convenience.
- Correctness over premature optimization.

## 2. Code Quality

- Write clean, idiomatic code that follows the conventions of the language and framework.
- Use meaningful, descriptive names for variables, functions, classes, and files.
- Keep functions focused on a single responsibility.
- Avoid unnecessarily large functions, deeply nested conditionals, and duplicated logic.
- Use proper types and avoid `any` or untyped code unless genuinely necessary.
- Separate business logic from API routes, UI components, and database operations.
- Handle errors explicitly and provide useful error messages.
- Avoid unnecessary abstractions, design patterns, and overengineering.

## 3. Comments and Documentation

Write comments like an experienced engineer explaining important decisions to another developer.

- Comments should sound natural, professional, and concise.
- Explain why something is done, not simply what the code does.
- Add comments for non-obvious business rules, edge cases, and architectural decisions.
- Avoid obvious comments that merely repeat the code.
- Do not add comments to every function or line.
- Keep comments accurate whenever the implementation changes.
- Use docstrings where they provide meaningful context, especially for public APIs and complex functions.

Comments should feel like they were written by a thoughtful human engineer, not generated automatically.

## 4. Architecture and Maintainability

- Follow the existing project architecture and conventions.
- Keep modules cohesive and responsibilities clearly separated.
- Prefer composition and straightforward dependency injection where appropriate.
- Avoid tightly coupled components and unnecessary dependencies.
- Do not introduce abstractions without a clear reason.
- Keep configuration separate from application logic.
- Use reusable code only when reuse genuinely improves maintainability.

## 5. Professional Development Practices

- Make minimal, focused changes when modifying existing code.
- Do not rewrite unrelated files or introduce unnecessary refactoring.
- Write tests for important business logic and edge cases.
- Never silently swallow exceptions.
- Avoid hardcoded secrets, credentials, and environment-specific values.
- Use consistent formatting and linting.
- Keep dependencies justified and up to date where practical.

## 6. Before Completing Any Task

Before considering a task complete:

1. Review the code for unnecessary complexity.
2. Check naming, types, and error handling.
3. Remove unused code and debugging statements.
4. Verify that comments are useful and accurate.
5. Run relevant tests and fix failures.
6. Ensure the implementation follows the existing architecture.

**Final principle:** Write code that a senior engineer would be comfortable reviewing, maintaining, and handing over to another team. Every implementation should feel intentional, professionally engineered, and written for long-term maintainability.