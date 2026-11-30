"""Launch Nova with python -m nova."""
def main():
    import argparse
    parser = argparse.ArgumentParser(description="Nova — local voice companion")
    parser.add_argument("--check", action="store_true", help="check imports and paths without opening audio devices")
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
    from nova.main import main as run
    run()


if __name__ == "__main__":
    main()
