"""List recording/playback devices without opening the microphone."""
def main():
    import sounddevice as sd
    print(sd.query_devices())


if __name__ == "__main__":
    main()
