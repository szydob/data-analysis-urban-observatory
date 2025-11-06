# data-analysis-urban-observatory-2025

Data pipeline for collecting and analyzing Urban Observatory sensor data using Python, MySQL, SQLAlchemy, and Power BI for Data Analysis Lab 2025.

[![Hourly Urban Observatory Data Ingestion](https://github.com/szydob/data-analysis-urban-observatory-2025/actions/workflows/data_pipeline.yaml/badge.svg?branch=main)](https://github.com/szydob/data-analysis-urban-observatory-2025/actions/workflows/data_pipeline.yaml)

## Installation

To set up the project, follow these steps:

1. Clone the repository:
   ```bash
   git clone https://github.com/szydob/data-analysis-urban-observatory-2025.git
   cd data-analysis-urban-observatory-2025
   ```

2. Install `uv` (if not already installed):
   ```bash
   pip install uv
   ```

3. Install the required dependencies using `uv`:
   ```bash
   uv sync
   ```

4. Install the Urban Observatory Python library:
   ```bash
   uv pip install https://api.v2.urbanobservatory.ac.uk/lib/uo-pyfetch.tar.gz
   ```

5. Set up the environment variables:
   - Copy the `.env_example` file to `.env`:
     ```bash
     cp .env_example .env
     ```
   - Update the [`.env`](.env ) file with your database credentials.

6. **Note**: The database has already been created on Azure. The database creation script (`src/db/db_creation/db_creation.py`) was used to set up the tables initially and does not need to be run again. This step is included for reference only.

## Project Structure

```
.env
.env_example
.gitignore
.python-version
pyproject.toml
README.md
.github/
    workflows/
        data_pipeline.yaml
src/
    __init__.py
    db/
        __init__.py
        api_data_ingestion.py
        db_config.yaml
        hourly_api_pull.py
        mock_data_gen.py
        db_creation/
            __init__.py
            db_creation.py
        sandbox/
            __init__.py
            api_test.ipynb
```

## Usage

### Running the Data Pipeline

To run the data ingestion pipeline, execute the following command:
```bash
python src/db/api_data_ingestion.py
```

### Running the Hourly API Pull

The hourly API pull is automated using a GitHub Actions workflow. The workflow runs every hour to fetch data from the Urban Observatory API. You can find the workflow configuration in [`.github/workflows/data_pipeline.yaml`](.github/workflows/data_pipeline.yaml).

**Note**: The following command is provided only for manual testing or debugging purposes:
```bash
python src/db/hourly_api_pull.py
```

**Note**: It is recommended to run these commands, including virtual environment activation, in Git Bash for the best compatibility, especially on Windows systems.

**Note**: The data should be updated up to an hour if the API is operational. Ensure the API is accessible to maintain up-to-date data.

### Generating Mock Data

You can generate mock data for testing purposes or if API isn't operational by using `generate_mock_sensor_data` from `mock_data_ingestion.py`

## GitHub Actions

The project includes a GitHub Actions workflow for automating the data pipeline. The workflow is located at [`.github/workflows/data_pipeline.yaml`](.github/workflows/data_pipeline.yaml ). It runs the pipeline every hour at 15 minutes past the hour and can also be triggered manually.

## Contributing

Contributions are welcome! Please follow these steps:

1. Fork the repository.
2. Create a new branch for your feature or bugfix.
3. Commit your changes and push the branch.
4. Open a pull request.

## License

This project is licensed under the MIT License. See the `LICENSE` file for details.

## Contribution Guidelines

### Commit and Branch Naming Conventions
We follow the [Conventional Commits](https://www.conventionalcommits.org/en/v1.0.0/) standard for commit messages. This ensures a consistent and meaningful commit history. Additionally, we use [Conventional Branches](http://conventional-branch.github.io/) for branch naming to maintain clarity and organization in our development workflow.

### Azure Database Credentials
This project uses Azure for database storage. To connect to the database, ensure you add your Azure database credentials to the `.env` file. You can use the provided `.env_example` file as a template. The required variables include:

```
DB_HOST=<your-database-host>
DB_USER=<your-database-username>
DB_PASSWORD=<your-database-password>
DB_NAME=<your-database-name>
```

### Additional Notes
- **Dependencies**: Ensure all dependencies listed in `pyproject.toml` as well as uo-pyfetch package are installed before running the project.
