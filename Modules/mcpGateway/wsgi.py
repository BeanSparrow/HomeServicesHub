from app import create_app

app = create_app()

if __name__ == "__main__":  # local dev: python wsgi.py  (port 5003)
    app.run(host="0.0.0.0", port=5003, debug=True)
