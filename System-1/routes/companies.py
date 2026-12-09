"""Company recruitment, employee contracts, and company financial views."""

from __future__ import annotations

import os

from flask import (Blueprint, abort, flash, redirect, render_template, request,
                   send_file, url_for)
from flask_login import current_user, login_required
from werkzeug.utils import safe_join

from models import (Company, CompanyJob, EmploymentContract, JobApplication, User)
from utils.db import db
from utils.security import UploadError, audit, rate_limit, save_upload

companies_bp = Blueprint("companies", __name__)


def _company_or_404(company_id: int):
    company = Company.get_by_id(company_id)
    if not company or not company.is_active:
        abort(404)
    return company


def _owner_company(company_id: int):
    company = _company_or_404(company_id)
    if company.owner_id != current_user.id and not current_user.is_admin:
        abort(403)
    return company


@companies_bp.route("/companies")
def index():
    return redirect(url_for("stocks.market"))


@companies_bp.route("/companies/<int:company_id>")
def profile(company_id):
    return redirect(url_for("stocks.company_detail", company_id=company_id))


@companies_bp.route("/companies/<int:company_id>/jobs/create", methods=["GET", "POST"])
@login_required
def create_job(company_id):
    company = _owner_company(company_id)
    if request.method == "POST":
        try:
            job = CompanyJob.create(
                company_id,
                request.form.get("title", ""),
                request.form.get("description", ""),
                int(request.form.get("positions", 1) or 1),
                float(request.form.get("salary_min", 0) or 0),
                float(request.form.get("salary_max", 0) or 0),
            )
            audit("company_job_created", target=company_id, job_id=job.id)
            flash("Job posted successfully.", "success")
            return redirect(url_for("stocks.company_detail", company_id=company_id))
        except (ValueError, TypeError) as exc:
            flash(str(exc), "error")
    return render_template("companies/create_job.html", company=company)


@companies_bp.route("/companies/<int:company_id>/jobs/<int:job_id>/close", methods=["POST"])
@login_required
def close_job(company_id, job_id):
    _owner_company(company_id)
    job = CompanyJob.get_by_id(job_id)
    if job and job.company_id == company_id:
        job.close()
        flash("Job closed.", "success")
    return redirect(url_for("stocks.company_detail", company_id=company_id))


@companies_bp.route("/companies/<int:company_id>/jobs/<int:job_id>/apply",
                    methods=["GET", "POST"])
@login_required
@rate_limit("job_apply", limit=10, window_seconds=60)
def apply(company_id, job_id):
    company = _company_or_404(company_id)
    job = CompanyJob.get_by_id(job_id)
    if not job or job.company_id != company_id or not job.is_active:
        flash("This job is not accepting applications.", "error")
        return redirect(url_for("stocks.company_detail", company_id=company_id))
    if company.owner_id == current_user.id:
        flash("You cannot apply to your own company.", "error")
        return redirect(url_for("stocks.company_detail", company_id=company_id))
    if request.method == "POST":
        cv_path = None
        file = request.files.get("cv")
        if file and file.filename:
            try:
                cv_path = save_upload(file, "cv_uploads", allowed_extensions={"pdf"},
                                      max_bytes=8 * 1024 * 1024, verify_image=False)
            except UploadError as exc:
                flash(str(exc), "error")
                return redirect(request.url)
        try:
            application = JobApplication.create(
                job_id, current_user.id,
                position=request.form.get("position") or job.title,
                skills=request.form.get("skills", ""),
                qualifications=request.form.get("qualifications", ""),
                experience=request.form.get("experience", ""),
                message=request.form.get("message", ""),
                cv_path=cv_path,
            )
            audit("job_application_submitted", target=company_id,
                  application_id=application.id)
            flash("Application submitted. Track its status under My Applications.", "success")
            return redirect(url_for("companies.my_applications"))
        except ValueError as exc:
            flash(str(exc), "error")
    return render_template("companies/apply.html", company=company, job=job)


@companies_bp.route("/companies/applications")
@login_required
def my_applications():
    applications = sorted(JobApplication.get_for_user(current_user.id),
                          key=lambda a: a.created_at, reverse=True)
    companies = {c.id: c for c in Company.get_all()}
    jobs = {j.id: j for j in [CompanyJob(**j) for j in db.find_all("company_jobs")]}
    return render_template("companies/my_applications.html", applications=applications,
                           companies=companies, jobs=jobs)


@companies_bp.route("/companies/<int:company_id>/applications")
@login_required
def applications(company_id):
    company = _owner_company(company_id)
    applications = sorted(JobApplication.get_for_company(company_id),
                          key=lambda a: a.created_at, reverse=True)
    jobs = {j.id: j for j in CompanyJob.get_by_company(company_id, active_only=False)}
    applicants = {u.id: u for u in User.get_all()}
    return render_template("companies/applications.html", company=company,
                           applications=applications, jobs=jobs, applicants=applicants)


@companies_bp.route("/companies/<int:company_id>/applications/<int:application_id>/<action>",
                    methods=["POST"])
@login_required
def application_action(company_id, application_id, action):
    _owner_company(company_id)
    application = JobApplication.get_by_id(application_id)
    if not application or application.company_id != company_id:
        abort(404)
    status_map = {"review": "under_review", "shortlist": "shortlisted",
                  "accept": "accepted", "reject": "rejected"}
    status = status_map.get(action)
    if not status:
        abort(404)
    if application.set_status(status, request.form.get("notes", "")):
        audit("job_application_status", target=application_id, status=status)
        flash(f"Application marked {status.replace('_', ' ')}.", "success")
    return redirect(url_for("companies.applications", company_id=company_id))


@companies_bp.route("/companies/<int:company_id>/applications/<int:application_id>/cv")
@login_required
def download_cv(company_id, application_id):
    _owner_company(company_id)
    application = JobApplication.get_by_id(application_id)
    if not application or application.company_id != company_id or not application.cv_path:
        abort(404)
    static_root = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "static")
    path = safe_join(static_root, application.cv_path)
    if not path or not os.path.isfile(path):
        abort(404)
    return send_file(path, mimetype="application/pdf", as_attachment=True,
                     download_name=f"cv-{application.id}.pdf")


@companies_bp.route("/companies/<int:company_id>/applications/<int:application_id>/hire",
                    methods=["POST"])
@login_required
def hire(company_id, application_id):
    _owner_company(company_id)
    application = JobApplication.get_by_id(application_id)
    if not application or application.company_id != company_id:
        abort(404)
    if application.status in {"rejected", "accepted"}:
        flash("This application has already been closed.", "error")
        return redirect(url_for("companies.applications", company_id=company_id))
    try:
        salary = float(request.form.get("salary_amount", 0))
        interval = int(request.form.get("interval_days", 7))
        contract = EmploymentContract.create(company_id, application.applicant_id,
                                             application.position, salary, interval)
        application.set_status("accepted", "Hired")
        audit("employee_hired", target=application.applicant_id,
              company_id=company_id, contract_id=contract.id)
        flash("Employee hired. Salary will be paid automatically from your account.", "success")
    except (ValueError, TypeError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("companies.applications", company_id=company_id))


@companies_bp.route("/companies/<int:company_id>/employees/<int:contract_id>/update", methods=["POST"])
@login_required
def update_employee(company_id, contract_id):
    company = _owner_company(company_id)
    contract = EmploymentContract.get_by_id(contract_id)
    if contract is None or contract.company_id != company.id:
        abort(404)
    try:
        contract.update_terms(request.form.get("salary_amount") or None,
                              request.form.get("interval_days") or None,
                              request.form.get("position") or None)
        audit("employee_contract_updated", target=contract.employee_id,
              company_id=company_id, contract_id=contract_id)
        flash("Employee contract updated.", "success")
    except (TypeError, ValueError) as exc:
        flash(str(exc), "error")
    return redirect(url_for("companies.employees", company_id=company_id))


@companies_bp.route("/companies/<int:company_id>/employees/create", methods=["GET", "POST"])
@login_required
def create_employee(company_id):
    company = _owner_company(company_id)
    if request.method == "POST":
        try:
            employee_id = int(request.form.get("employee_id"))
            contract = EmploymentContract.create(
                company_id, employee_id, request.form.get("position", "Employee"),
                float(request.form.get("salary_amount", 0)),
                int(request.form.get("interval_days", 7)),
                request.form.get("start_at") or None,
                request.form.get("end_at") or None,
            )
            audit("employee_contract_created", target=employee_id,
                  company_id=company_id, contract_id=contract.id)
            flash("Employee contract created. Payroll will run automatically.", "success")
            return redirect(url_for("companies.employees", company_id=company_id))
        except (TypeError, ValueError) as exc:
            flash(str(exc), "error")
    return render_template("companies/create_employee.html", company=company,
                           users=[u for u in User.get_all() if not u.is_admin])


@companies_bp.route("/companies/<int:company_id>/employees")
@login_required
def employees(company_id):
    company = _owner_company(company_id)
    contracts = EmploymentContract.get_for_company(company_id)
    users = {u.id: u for u in User.get_all()}
    payments = [p for p in db.find_all("salary_payments", {"company_id": company_id})]
    payments.sort(key=lambda p: p.get("timestamp", ""), reverse=True)
    return render_template("companies/employees.html", company=company,
                           contracts=contracts, users=users, payments=payments[:50])


@companies_bp.route("/companies/<int:company_id>/employees/<int:contract_id>/<action>",
                    methods=["POST"])
@login_required
def contract_action(company_id, contract_id, action):
    _owner_company(company_id)
    contract = EmploymentContract.get_by_id(contract_id)
    if not contract or contract.company_id != company_id:
        abort(404)
    if action == "pause":
        contract.pause()
        flash("Contract paused.", "success")
    elif action == "resume":
        contract.resume()
        flash("Contract resumed.", "success")
    elif action == "terminate":
        contract.terminate()
        flash("Contract terminated.", "success")
    else:
        abort(404)
    audit("employment_contract_action", target=contract_id, contract_action=action)
    return redirect(url_for("companies.employees", company_id=company_id))


@companies_bp.route("/employment")
@login_required
def my_employment():
    contracts = EmploymentContract.get_for_employee(current_user.id)
    companies = {c.id: c for c in Company.get_all()}
    payments = [p for p in db.find_all("salary_payments", {"employee_id": current_user.id})]
    payments.sort(key=lambda p: p.get("timestamp", ""), reverse=True)
    return render_template("companies/my_employment.html", contracts=contracts,
                           companies=companies, payments=payments[:50])
