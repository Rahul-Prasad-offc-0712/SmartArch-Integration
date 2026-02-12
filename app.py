from flask import Flask, request, jsonify, render_template
import requests
import urllib3
import ast

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

app = Flask(__name__)

# ==================================================
# 🔐 ODOO CONFIG
# ==================================================
ODOO_URL = "https://intranet-stratvals-stg-01162926-28563801.dev.odoo.com/"
ODOO_DB = "intranet-stratvals-stg-01162926-28563801"
ODOO_USERNAME = "rahul.prasad@stratvals.com"
ODOO_PASSWORD = "76b13946ecbbfed23838bfef455b579201c49933"

ODOO_EMPLOYEE_MODEL = "x_employee"
ODOO_PROJECT_MODEL = "x_projects"

# ==================================================
# 🔐 SMARTARCH CONFIG
# ==================================================
# SMARTARCH_BASE = "http://localhost:8001"
SMARTARCH_BASE = "https://test-api-smarteditor.stratvals.com"
SMARTARCH_LOGIN_URL = SMARTARCH_BASE + "/api/auth/login"
SMARTARCH_INVITE_URL = SMARTARCH_BASE + "/api/user/invite?changePasswordRequired=true"
REGISTER_URL = SMARTARCH_BASE + "/api/auth/register"
LOGIN_URL = SMARTARCH_BASE + "/api/auth/login"
ORG_CREATE_URL = SMARTARCH_BASE + "/api/organization"

# ==================================================
# ✅ ODOO AUTH FUNCTION (FIXED)
# ==================================================
def odoo_authenticate():
    payload = {
        "jsonrpc": "2.0",
        "method": "call",
        "params": {
            "service": "common",
            "method": "login",
            "args": [
                ODOO_DB,
                ODOO_USERNAME,
                ODOO_PASSWORD
            ]
        },
        "id": 1
    }

    try:
        res = requests.post(
            ODOO_URL + "/jsonrpc",
            json=payload,
            timeout=20
        )
        uid = res.json().get("result")
        if not uid:
            print("❌ Odoo login failed:", res.text)
        return uid
    except Exception as e:
        print("❌ Odoo auth exception:", e)
        return None
    
    
# ==================================================
# ✅ PROJECT STATUS MAPPER (SMARTARCH → ODOO)
# ==================================================
def map_project_status(status):
    if not status:
        return "Active"

    status = str(status).lower()

    if status in ["active"]:
        return "Active"
    if status in ["inactive"]:
        return "Inactive"
    if status in ["completed", "done"]:
        return "Completed"

    return "Active"   # safe default


# ==================================================
# 🔍 GET ROLE ID FROM ODOO (x_roles)
# ==================================================
def get_odoo_role_id(uid, role_name):
    payload = {
        "jsonrpc": "2.0",
        "method": "call",
        "params": {
            "service": "object",
            "method": "execute_kw",
            "args": [
                ODOO_DB,
                uid,
                ODOO_PASSWORD,
                "x_roles",  # ⚠️ change if your role model name is different
                "search",
                [[["name", "=", role_name]]],
                {"limit": 1}
            ]
        },
        "id": 99
    }

    res = requests.post(
        ODOO_URL + "/jsonrpc",
        json=payload,
        timeout=20
    ).json()

    ids = res.get("result", [])
    return ids[0] if ids else None


# ==================================================
# 👁️ PREVIEW BULK EMPLOYEES (FROM ODOO BUTTON)
# ==================================================
@app.route("/preview_bulk_employees")
def preview_bulk_employees():

    employees_raw = request.args.get("employees")
    employees = ast.literal_eval(employees_raw) if employees_raw else []

    return render_template(
        "employee_bulk_preview.html",
        employees=employees
    )

# ==================================================
# 👁️ PREVIEW BULK PROJECTS (FROM ODOO BUTTON)
# ==================================================
@app.route("/preview_bulk_projects")
def preview_bulk_projects():

    project = {
        "name": request.args.get("name"),
        "description": request.args.get("description"),
        "status": request.args.get("status"),
        "iconName": request.args.get("iconName"),
        "imageUrl": request.args.get("imageUrl"),
        "annotationName": request.args.get("annotationName")
    }

    return render_template(
        "project_bulk_preview.html",
        project=project
    )

# ==================================================
# 🚀 CREATE MULTIPLE EMPLOYEES IN SMARTARCH
# ==================================================
@app.route("/create_multiple_employees", methods=["POST"])
def create_multiple_employees():

    data = request.get_json(force=True)

    admin_email = data.get("admin_email")
    admin_password = data.get("admin_password")
    employees = data.get("employees", [])

    # ------------------------------
    # 🔐 LOGIN TO SMARTARCH
    # ------------------------------
    login_res = requests.post(
        SMARTARCH_LOGIN_URL,
        json={
            "email": admin_email,
            "password": admin_password
        },
        timeout=15,
        verify=False
    )

    try:
        login_json = login_res.json()
    except:
        return jsonify({
            "error": "SmartArch backend not reachable",
            "raw": login_res.text
        }), 500

    token = (
        login_json
        .get("data", {})
        .get("tokens", {})
        .get("access", {})
        .get("token")
    )

    if not token:
        return jsonify({
            "error": "SmartArch login failed",
            "response": login_json
        }), 401

    headers = {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json"
    }

    # 🔁 ROLE MAP
    role_map = {
        "ADMIN": "INSPECTOR",
        "MANAGER": "MANAGER",
        "INSPECTOR": "INSPECTOR",
        "AUDITOR": "INSPECTOR"
    }

    results = []

    # ------------------------------
    # 👥 CREATE EMPLOYEES
    # ------------------------------
    for emp in employees:

        name = emp.get("name") or "Odoo User"
        email = emp.get("email")
        role = emp.get("role")

        if not email:
            results.append({
                "employee": None,
                "status": "failed",
                "reason": "Email missing"
            })
            continue

        safe_role = role_map.get((role or "").upper(), "INSPECTOR")

        payload = {
            "name": name,
            "email": email,
            "role": safe_role
        }

        res = requests.post(
            SMARTARCH_INVITE_URL,
            json=payload,
            headers=headers,
            timeout=15,
            verify=False
        )

        try:
            res_json = res.json()
        except:
            res_json = {"raw": res.text}

        # 📌 EMAIL ALREADY EXISTS
        if (
            res.status_code in [400, 409]
            and "email" in str(res_json).lower()
            and "already" in str(res_json).lower()
        ):
            results.append({
                "employee": email,
                "status": "exists"
            })
            continue

        # 🔐 EXTRACT AUTO-GENERATED PASSWORD
        password = None
        if isinstance(res_json, dict):
            password = (
                res_json.get("data", {}).get("password")
                or res_json.get("password")
            )

        # ✅ SUCCESS
        if res.status_code in [200, 201]:
            results.append({
                "employee": email,
                "password": password,
                "passwordGenerated": True,
                "passwordNote": "Password was randomly auto-generated by SmartArch",
                "status": "created"
            })
        else:
            results.append({
                "employee": email,
                "status": "failed",
                "response": res_json
            })

    # ------------------------------
    # 📊 SUMMARY
    # ------------------------------
    return jsonify({
        "summary": {
            "total": len(employees),
            "created": len([r for r in results if r["status"] == "created"]),
            "exists": len([r for r in results if r["status"] == "exists"])
        },
        "results": results
    })

    
    
# ==================================================
# 🚀 CREATE MULTIPLE PROJECTS IN SMARTARCH
# ==================================================
@app.route("/create_multiple_projects", methods=["POST"])
def create_multiple_projects():

    data = request.get_json(force=True)

    admin_email = data["admin_email"]
    admin_password = data["admin_password"]
    projects = data["projects"]

    # LOGIN
    login = requests.post(
        SMARTARCH_LOGIN_URL,
        json={"email": admin_email, "password": admin_password},
        timeout=15,
        verify=False
    ).json()

    token = login.get("data",{}).get("tokens",{}).get("access",{}).get("token")
    if not token:
        return jsonify({"error":"Login failed","resp":login}),401

    headers={
        "Authorization":"Bearer "+token,
        "Content-Type":"application/json"
    }

    results=[]

    for p in projects:
        res = requests.post(
            SMARTARCH_BASE + "/api/model",
            headers=headers,
            json={
                "name": p["name"],
                "description": p["description"],
                "status": p.get("status","active"),
                "iconName": p.get("iconName"),
                "imageUrl": p.get("imageUrl"),
                "annotationName": p.get("annotationName")
            },
            timeout=20
        )

        try:
            r=res.json()
        except:
            r={"raw":res.text}

        results.append({
            "project":p["name"],
            "status":res.status_code,
            "response":r
        })

    return jsonify(results)


# ==================================================
# 🔁 SMARTARCH → ODOO EMPLOYEE WEBHOOK
# ==================================================
@app.route("/smartarch/webhook/employee", methods=["POST"])
def smartarch_to_odoo_employee_sync():
    try:
        data = request.get_json(force=True)
        print("📥 Incoming Employee Payload:", data)

        name = data.get("name") or "SmartArch User"
        email = data.get("email")
        role = data.get("role")
        status = data.get("status")
        password = data.get("password")
        
        # # smartarch_to_odoo_employee_sync()

        # if role and role.upper() == "ORGANIZATION ADMIN":
        #     print("⏭️ Skipping Organization Admin employee sync")
        #     return jsonify({
        #         "message": "Organization admin ignored"
        #     }), 200


        if not email:
            return jsonify({"error": "Email required"}), 400

        uid = odoo_authenticate()
        if not uid:
            return jsonify({"error": "Odoo auth failed"}), 500

        role_map = {
            "MANAGER": "Manager",
            "INSPECTOR": "Auditor",   # 🔥 IMPORTANT CHANGE
            "AUDITOR": "Auditor"
        }


        status_map = {
            "ACTIVE": "Active",
            "INACTIVE": "Inactive"
        }

        safe_role = role_map.get((role or "").upper(), "Auditor")
        safe_status = status_map.get((status or "").upper(), "Active")

        # SEARCH EMPLOYEE
        search_payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "service": "object",
                "method": "execute_kw",
                "args": [
                    ODOO_DB,
                    uid,
                    ODOO_PASSWORD,
                    ODOO_EMPLOYEE_MODEL,
                    "search",
                    [[["x_studio_email", "=", email]]]
                ]
            },
            "id": 1
        }

        result_ids = requests.post(
            ODOO_URL + "/jsonrpc",
            json=search_payload,
            timeout=20
        ).json().get("result", [])

        odoo_values = {
            "x_name": name,                
            "x_studio_name": name,
            "x_studio_email": email,
            "x_studio_roles": safe_role,
            "x_studio_status": safe_status,
            "x_studio_password": password
        }

        # UPDATE
        if result_ids:
            update_payload = {
                "jsonrpc": "2.0",
                "method": "call",
                "params": {
                    "service": "object",
                    "method": "execute_kw",
                    "args": [
                        ODOO_DB,
                        uid,
                        ODOO_PASSWORD,
                        ODOO_EMPLOYEE_MODEL,
                        "write",
                        [[result_ids[0]], odoo_values]
                    ]
                },
                "id": 2
            }

            requests.post(ODOO_URL + "/jsonrpc", json=update_payload, timeout=20)

            return jsonify({
                "message": "Employee updated in Odoo",
                "email": email
            }), 200

        # CREATE
        create_payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "service": "object",
                "method": "execute_kw",
                "args": [
                    ODOO_DB,
                    uid,
                    ODOO_PASSWORD,
                    ODOO_EMPLOYEE_MODEL,
                    "create",
                    [odoo_values]
                ]
            },
            "id": 3
        }

        res = requests.post(ODOO_URL + "/jsonrpc", json=create_payload, timeout=20)
        if "error" in res.json():
            return jsonify(res.json()), 500

        return jsonify({
            "message": "Employee created in Odoo",
            "email": email
        }), 201

    except Exception as e:
        print("❌ Employee Webhook Error:", str(e))
        return jsonify({"error": str(e)}), 500
    
# ==================================================
# 🔁 SMARTARCH → ODOO PROJECTS WEBHOOK
# ==================================================
    


@app.route("/smartarch/webhook/project", methods=["POST"])
def smartarch_to_odoo_project():
    try:
        data = request.get_json(force=True)
        print("📥 Incoming Project Payload:", data)

        uid = odoo_authenticate()
        if not uid:
            return jsonify({"error": "Odoo auth failed"}), 500

        project_name = data.get("name")

        if not project_name:
            return jsonify({"error": "Project name required"}), 400

        odoo_values = {
            "x_name": project_name,  # 🔥 mandatory
            "x_studio_project_name": project_name,
            "x_studio_description": data.get("description"),
            "x_studio_status": map_project_status(data.get("status")),
            "x_studio_icon": data.get("iconName"),
            "x_studio_image_url": data.get("imageUrl"),
            "x_studio_annotation": data.get("annotationName")
        }

        # 🔍 SEARCH EXISTING PROJECT
        search_payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "service": "object",
                "method": "execute_kw",
                "args": [
                    ODOO_DB,
                    uid,
                    ODOO_PASSWORD,
                    ODOO_PROJECT_MODEL,
                    "search",
                    [[["x_studio_project_name", "=", project_name]]]
                ]
            },
            "id": 10
        }

        result_ids = requests.post(
            ODOO_URL + "/jsonrpc",
            json=search_payload,
            timeout=20
        ).json().get("result", [])

        # 🔁 UPDATE
        if result_ids:
            update_payload = {
                "jsonrpc": "2.0",
                "method": "call",
                "params": {
                    "service": "object",
                    "method": "execute_kw",
                    "args": [
                        ODOO_DB,
                        uid,
                        ODOO_PASSWORD,
                        ODOO_PROJECT_MODEL,
                        "write",
                        [[result_ids[0]], odoo_values]
                    ]
                },
                "id": 11
            }

            requests.post(
                ODOO_URL + "/jsonrpc",
                json=update_payload,
                timeout=20
            )

            return jsonify({"message": "Project updated in Odoo"}), 200

        # ➕ CREATE
        create_payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {
                "service": "object",
                "method": "execute_kw",
                "args": [
                    ODOO_DB,
                    uid,
                    ODOO_PASSWORD,
                    ODOO_PROJECT_MODEL,
                    "create",
                    [odoo_values]
                ]
            },
            "id": 12
        }

        res = requests.post(
            ODOO_URL + "/jsonrpc",
            json=create_payload,
            timeout=20
        )

        if "error" in res.json():
            return jsonify(res.json()), 500

        return jsonify({"message": "Project created in Odoo"}), 201

    except Exception as e:
        print("❌ Project Webhook Error:", e)
        return jsonify({"error": str(e)}), 500

# ---------------------------------------------
# PREVIEW PAGE
# ---------------------------------------------
@app.route("/preview_organization")
def preview_organization():
    org = {
        "name": request.args.get("name"),
        "type": request.args.get("type"),
        "description": request.args.get("description"),
        "contact": request.args.get("contact"),
        "employees": request.args.get("employees"),
        "email": request.args.get("email"),
        "password": request.args.get("password")
    }

    return render_template("organization_preview.html", org=org)


# ---------------------------------------------
# CREATE ORGANIZATION
# ---------------------------------------------
@app.route("/create_organization", methods=["POST"])
def create_organization():

    data = request.json

    email = data["email"]
    password = data["password"]

    # ---------------------------
    # 1️⃣ REGISTER (ignore failure)
    # ---------------------------
    register_payload = {
        "email": email,
        "password": password,
        "confirmPassword": password,
        "name": data["name"]
    }
    print(register_payload)
    try:
        requests.post(REGISTER_URL, json=register_payload, timeout=15)
    except:
        pass  # ignore register errors

    # ---------------------------
    # 2️⃣ LOGIN
    # ---------------------------
    login_res = requests.post(
        LOGIN_URL,
        json={"email": email, "password": password},
        timeout=15
    )

    login_json = login_res.json()

    token = (
        login_json
        .get("data", {})
        .get("tokens", {})
        .get("access", {})
        .get("token")
    )

    if not token:
        return jsonify({
            "error": "Login failed",
            "response": login_json
        }), 401

    # ---------------------------
    # 3️⃣ CREATE ORGANIZATION
    # ---------------------------
    headers = {
        "Authorization": "Bearer " + token,
        "Content-Type": "application/json"
    }

    org_payload = {
        "name": data["name"],
        "type": data["type"],
        "description": data["description"],
        "contactInfo": data["contact"],
        "employeesCount": data["employees"]
    }

    org_res = requests.post(
        ORG_CREATE_URL,
        json=org_payload,
        headers=headers,
        timeout=20
    )

    return jsonify(org_res.json()), org_res.status_code

# ==================================================
# ▶ RUN SERVER
# ==================================================
if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)



