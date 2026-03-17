# THE REFINERY - System Patterns

## Architecture Overview
The project is transitioning from a **monolithic script** (`the_refinery.py`) to a **Hexagonal Architecture (Ports and Adapters)**. This structure separates core business logic (Domain) from external systems (Infrastructure).

### Components & Responsibilities
- **RefineryDB**: Tracks files and processing state in SQLite.
- **VideoAnalyzer**: Computes SHA-256, extracts metadata (FFmpeg), and builds pHash signatures.
- **OrganizationManager**: Moves duplicates to review areas and organizes files by quality.
- **RefineryEngine**: Orchestrates phases, updates the terminal UI, and coordinates logging.

### Layers (Hexagonal)
1. **Domain (Core)**: Pure logic for video deduplication phases. Zero external dependencies.
2. **Ports (Interfaces)**: Definitions for how the domain interacts with the outside world.
3. **Adapters (Infrastructure)**: Concrete implementations (SQLite, FFmpeg, Filesystem).
4. **Entrypoints**: CLI layer that initializes adapters and triggers services.

### Core Patterns
1. **Inside-Out Dependency**: All dependencies point towards the Domain.
2. **Port-Adapter Separation**: Infrastructure details are encapsulated within adapters.
3. **Phase-Based Processing**: Logic structured into 5 distinct phases (0-4).
4. **Resume-able operations** through status flags.
5. **Graceful degradation** for broken files and task failures.
6. **Iterative matching** to avoid excessive memory usage.
