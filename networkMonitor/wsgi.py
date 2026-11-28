from web import create_app

app = create_app()

if __name__ == "__main__":  # local dev: python wsgi.py  (port 5002)
    app.run(host="0.0.0.0", port=5002, debug=True)
