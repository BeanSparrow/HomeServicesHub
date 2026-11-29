from app import create_app

app = create_app()

if __name__ == "__main__":  # local dev: python wsgi.py  (set DOCKER_URL to a reachable proxy)
    app.run(host="0.0.0.0", port=5004, debug=True, use_reloader=False)
