# HIPOS - Holistic Institutional Post-event Output and Segregation

HIPOS is a web-based system for managing campus cleanup activities after events. It helps organizers assign cleanup areas, allows members to submit cleanup records with photo evidence, and lets reviewers check and approve completed work.

This project is being developed using Django and Supabase PostgreSQL for Project Development 1.

## Features

- User registration with input validation
- Login and logout using Django authentication
- Role-based dashboards for Event Organizers, Cleanup Members, and Reviewers
- User profile viewing and editing
- Event creation and management
- Cleanup area creation and member assignments
- Cleanup status tracking
- Waste category and quantity recording
- Photo evidence uploads
- Submission review and approval
- Django Admin for managing users, roles, events, and cleanup records

## Technologies Used

- Python
- Django
- HTML and CSS with Django templates
- Supabase PostgreSQL
- Git and GitHub

## Project Setup

### 1. Open the project

Open the `HIPOS-Abarquez-Yohann-G8` folder in VS Code.

Open the terminal and make sure you are in the folder containing `manage.py`.

### 2. Create a virtual environment

For Windows PowerShell, run:

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
```

Install the project dependencies:

```powershell
python -m pip install --upgrade pip
pip install -r requirements.txt
```

If PowerShell blocks activation, you can use Command Prompt instead:

```bat
venv\Scripts\activate.bat
```

### 3. Configure the database

HIPOS uses Supabase PostgreSQL as its database.

My local `.env` file contains the connection settings for my Supabase project. This file is excluded from GitHub because it contains private database credentials.

If you are setting up the project on another computer, copy `.env.example` to `.env` and enter your own Supabase database credentials. The connection settings must use the correct host, port, username, database name, and SSL mode. Set a real random `SECRET_KEY`; use `DEBUG=True` only for local development, and set `DEBUG=False` for deployment.

Never upload your `.env` file or database password to GitHub. The example file contains placeholders only.

### 4. Set up the database tables

Run the following commands:

```powershell
python manage.py migrate
python manage.py seed_categories
```

These commands create the database tables using the existing migrations and add the default waste categories.

If you change the database models during development, create and commit the corresponding migration files:

```powershell
python manage.py makemigrations
python manage.py migrate
```

### 5. Create an administrator account

Run:

```powershell
python manage.py createsuperuser
```

Follow the prompts to create your username, email address, and password.

### 6. Run HIPOS

Start the development server:

```powershell
python manage.py runserver
```

Open the following addresses in your browser:

- Main website: http://127.0.0.1:8000/
- Django Admin: http://127.0.0.1:8000/admin/

Keep the terminal open while using the website. If the computer restarts or the server stops, activate the virtual environment and run the server command again.

## User Roles

### Event Organizer
Creates events, manages cleanup areas, and assigns members to cleanup activities.

### Cleanup Member
Views assigned cleanup areas, records waste information, uploads photo evidence, and submits completed work for review.

### Reviewer
Checks cleanup submissions and either approves them or marks them as needing further cleanup.

Newly registered accounts receive the Cleanup Member role by default. An administrator can assign the other roles through Django Admin.

## Reviewer Decisions and Resubmission

Only an account with the Reviewer role can record a decision on a cleanup submission. Review decisions are accepted only while the submission has the `SUBMITTED` status.

Available decisions are:

- **Approve Cleanup** - marks the submission as `COMPLETED` and retains the decision in review history.
- **Needs More Cleanup** - requires meaningful reviewer feedback, marks the submission as `NEEDS_CLEANUP`, and clears its submitted timestamp.

Approval and return decisions are written together with the submission status update. Once a submission leaves the submitted-for-review state, repeated review requests cannot create another decision.

A returned submission remains available to its Cleanup Member. The member can update the cleanup notes and evidence, then submit the work again. Resubmission returns the record to `SUBMITTED`, where another Reviewer decision can be made. Previous reviewer decisions remain visible in the submission's review history.

### Reviewer Manual Checklist

1. Log in as a Reviewer and open the reviewer dashboard.
2. Open a submission that is awaiting review.
3. Try to return it without comments and verify that the submission stays submitted and no review is created.
4. Enter clear improvement instructions, return the submission, and verify its `NEEDS_CLEANUP` status.
5. Log in as the Cleanup Member who owns the submission.
6. Open the returned submission, update its notes and add valid photo evidence, then resubmit it.
7. Verify that it returns to `SUBMITTED` and appears in the reviewer dashboard again.
8. Log in as the Reviewer and approve or return the resubmitted work.
9. Verify that both decisions appear in review history.
10. Repeat an old review POST or try to review a completed record and verify that no duplicate decision is created.

## Photo Uploads

During local development, uploaded photos are stored in the project's `media/` directory. The database stores the related photo information and file path. Remote image storage can be added later if needed.

## Deleting Cleanup Submissions

A Cleanup Member can delete an unfinished cleanup submission only while it has the `IN_PROGRESS` status. The delete action is available on the member's submission detail page and requires a POST request with CSRF protection.

Deletion is restricted by both the interface and server-side validation:

- Only the member who owns the submission can delete it.
- Pending, submitted-for-review, completed, and needs-cleanup submissions cannot be deleted.
- Organizers and reviewers cannot use the member deletion operation.
- Unsupported methods such as GET cannot delete a submission.

Deleting an in-progress submission removes its related waste records and photo evidence database records through the existing database relationships. A `PhotoEvidence` pre-delete signal schedules removal of each physical evidence file after the database transaction commits, including when photo rows are deleted through a cascading submission deletion. Evidence images are served through a login-protected `/evidence/<id>/` endpoint with the same owner/role access rules as submission records; raw media URLs are not exposed by the development URL configuration. Failures to remove a file are logged for troubleshooting.

### Manual deletion checklist

1. Log in as a Cleanup Member assigned to a cleanup area.
2. Start cleanup and verify that the submission is `IN_PROGRESS`.
3. Open the submission detail page.
4. Confirm that **Delete submission** appears and that clicking it asks for confirmation.
5. Cancel the confirmation and verify that the submission remains.
6. Confirm the deletion and verify that the submission and its evidence disappear and that the area page opens.
7. Attempt to open or delete a submitted, completed, or needs-cleanup submission.
8. Verify that no delete action or deletion is allowed for those states.
9. Log in as another member and verify that they cannot delete or see the owner's delete action.

## Automated Tests

Run the automated test suite from the folder containing `manage.py`:

```powershell
python manage.py test
```

The tests cover account registration, role access, cleanup submission validation, ownership restrictions, deletion rules, reviewer decisions, resubmission, custom error pages, and physical evidence-file cleanup. `python manage.py test` uses an isolated in-memory SQLite test database by default and does not connect to or delete data from Supabase. The running application continues to use the PostgreSQL/Supabase configuration from `.env`. Only set `HIPOS_TEST_DATABASE=postgres` if you have deliberately configured a separate disposable PostgreSQL test database.

Run Django's deployment checks separately when reviewing the production configuration:

```powershell
python manage.py check --deploy
```

## GitHub and Security

The repository is public, but private configuration files must not be uploaded.

The `.gitignore` file excludes the following:

- `.env`
- `venv/`
- `.venv/`
- `__pycache__/`
- Python cache files
- The local SQLite database file

The project uses Django's built-in authentication system for password hashing and account management. Core member views filter records by the authenticated owner; organizer and reviewer roles retain their authorized read access. The application also uses custom 404/500 templates when `DEBUG=False`, CSRF protection, transactional multi-step writes, and model/form validation for the minimum waste quantity, and upload size/extensions.

## Development Notes

HIPOS is an ongoing academic project. Features may be improved as development continues, including the interface, validation, cleanup workflow, and deployment configuration.

For local coursework, Django's development settings can be used. Before deploying the application publicly, the secret key, debug settings, allowed hosts, and other security settings must be configured appropriately.