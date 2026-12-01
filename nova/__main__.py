"""Launch Nova with python -m nova."""
def main():
    import argparse
    parser = argparse.ArgumentParser(description="Nova — local voice companion")
    parser.add_argument("--check", action="store_true", help="check imports and paths without opening audio devices")
    parser.add_argument("--no-overlay", action="store_true", help="run the voice companion in the console")
    args = parser.parse_args()
    if args.check:
        from nova.config import PROJECT_ROOT, MEMORY_PATH, PIPER_MODEL_PATH, USE_MODEL_LADDER, LOCAL_LLM_MODEL
        import nova.skills as skills
        print(f"Project: {PROJECT_ROOT}")
        print(f"Model: {LOCAL_LLM_MODEL}; automatic ladder: {USE_MODEL_LADDER}")
        print(f"Memory: {MEMORY_PATH}")
        print(f"Piper: {PIPER_MODEL_PATH}")
        print(f"Registered skills: {len(skills.all_skills())}")
        return
    import sys
    if sys.stdout is None or sys.stderr is None:
        from nova.config import PROJECT_ROOT
        path=PROJECT_ROOT/"logs"/"nova-console.log"
        path.parent.mkdir(parents=True,exist_ok=True)
        if path.exists() and path.stat().st_size>2_000_000:
            path.replace(path.with_suffix(".previous.log"))
        stream=path.open("a",encoding="utf-8",buffering=1)
        sys.stdout=sys.stdout or stream
        sys.stderr=sys.stderr or stream
    from nova.main import main as run
    run(overlay=not args.no_overlay)


if __name__ == "__main__":
    main()
