from listener import listen_channel_faders


if __name__ == "__main__":
    try:
        listen_channel_faders()
    except KeyboardInterrupt:
        print("\nStopped.")
