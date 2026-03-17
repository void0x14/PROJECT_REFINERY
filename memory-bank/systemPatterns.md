# THE REFINERY - System Patterns

## Architecture Overview
The project has successfully transitioned from a **monolithic script** (`the_refinery.py`) to a **Hexagonal Architecture (Ports and Adapters)**. This structure strictly separates pure core business logic (Domain) from external systems (Infrastructure).

### Components & Responsibilities
- **Domain Models (`src/domain/model.py`)**: Pure dataclasses/enums containing configuration, file statuses, and basic entity structures without external knowledge.
- **Domain Ports (`src/domain/ports.py`)**: Abstract base interfaces defining expected actions for Repositories, FileSystems, and Analyzers.
- **Application Service (`src/domain/service.py`)**: `RefineryService` orchestrates the extraction phases and yields independent events decoupled from UI.
- **Infrastructure Adapters (`src/infrastructure/`)**:
  - `SqliteVideoRepository`: Concrete DB implementation.
  - `SystemVideoAnalyzer`: Computes hashes and spawns FFmpeg.
  - `NativeFileManager`: Deals directly with OS `shutil` and file paths.
- **Entrypoints (`src/entrypoints/cli.py`)**: CLI layer that wire-ups components (Dependency Injection), initializes adapters & configs, and acts as the presentation layer (Rich Output).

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
