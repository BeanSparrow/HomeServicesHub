from app import create_app

app = create_app()

if __name__ == "__main__":  # local dev: python wsgi.py
    app.run(host="127.0.0.1", port=5005)
