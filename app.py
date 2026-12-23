from flask import Flask, jsonify, render_template, request
import sqlite3
import store


def create_app(db_path=store.DB_PATH):
    app=Flask(__name__)
    with store.connect(db_path) as c:
        store.init(c)

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.errorhandler(store.RuleError)
    def rule_error(e):
        return jsonify(error=str(e)), 400

    @app.errorhandler(sqlite3.IntegrityError)
    def integrity_error(e):
        return jsonify(error="Данные изменились или указаны неверно. Обновите расписание."), 409

    def data():
        body=request.get_json(silent=True)
        if not isinstance(body,dict):
            raise store.RuleError("Ожидается JSON-объект.")
        return body

    def number(v):
        if type(v) is not int or v<1:
            raise store.RuleError("Укажите корректный идентификатор.")
        return v

    @app.get("/api/state")
    def state():
        with store.connect(db_path) as c, store.transaction(c):
            week=request.args.get("week")
            if week:
                store.ensure_week(c,week)
            return jsonify(store.state(c))

    @app.post("/api/requests")
    def new():
        d=data()
        with store.connect(db_path) as c, store.transaction(c):
            rid=store.create_request(c,number(d.get("lesson_id")),number(d.get("student_id")),d.get("initiator"),d.get("reason"))
        return jsonify(id=rid),201

    @app.get("/api/requests/<int:rid>/suggestions")
    def suggestions(rid):
        with store.connect(db_path) as c, store.transaction(c):
            return jsonify(store.suggestions(c,rid))

    @app.get("/api/requests/<int:rid>/availability")
    def availability(rid):
        with store.connect(db_path) as c, store.transaction(c):
            return jsonify(store.availability(c,rid,request.args.get("week"),request.args.get("mode","time")))

    @app.post("/api/requests/<int:rid>/resolve")
    def resolve(rid):
        d=data()
        with store.connect(db_path) as c, store.transaction(c):
            store.resolve(c,rid,d.get("mode"),d.get("confirmed"),d.get("start"),number(d.get("target_id")) if d.get("mode")=="group" else None,d.get("allow_other"))
        return jsonify(ok=True)

    @app.post("/api/requests/<int:rid>/cancel")
    def cancel(rid):
        with store.connect(db_path) as c,store.transaction(c):
            store.cancel(c,rid)
        return jsonify(ok=True)

    @app.post("/api/requests/<int:rid>/undo")
    def undo(rid):
        with store.connect(db_path) as c,store.transaction(c):
            store.undo(c,rid)
        return jsonify(ok=True)

    return app


if __name__=="__main__":
    create_app().run(host="127.0.0.1",port=5000,debug=False)
