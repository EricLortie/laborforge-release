# Phase 1 Testing Suite Runner for Windows
# This script runs all Phase 1 tests to validate the testing framework

param(
    [switch]$Docker,
    [switch]$Verbose,
    [ValidateSet("rbac", "streaming", "tools", "all")]
    [string]$TestType = "all"
)

Write-Host "Phase 1 Testing Suite Runner" -ForegroundColor Green
Write-Host "=" * 50 -ForegroundColor Green

# Function to run commands and handle output
function Run-Command {
    param(
        [string]$Command,
        [string]$Description,
        [bool]$Verbose = $false
    )
    
    Write-Host "`nRunning: $Description" -ForegroundColor Yellow
    Write-Host "Command: $Command" -ForegroundColor Gray
    
    try {
        if ($Verbose) {
            Invoke-Expression $Command
            $exitCode = $LASTEXITCODE
        } else {
            $result = Invoke-Expression $Command 2>&1
            $exitCode = $LASTEXITCODE
            
            if ($result) {
                Write-Host "Output:" -ForegroundColor Cyan
                Write-Host $result
            }
        }
        
        if ($exitCode -eq 0) {
            Write-Host "SUCCESS: $Description completed successfully" -ForegroundColor Green
            return $true
        } else {
            Write-Host "ERROR: $Description failed with exit code $exitCode" -ForegroundColor Red
            return $false
        }
    } catch {
        Write-Host "ERROR: $Description failed with error: $_" -ForegroundColor Red
        return $false
    }
}

# Function to run pytest tests
function Run-PytestTests {
    param(
        [string]$TestPath,
        [string]$Description,
        [bool]$Verbose = $false
    )
    
    Write-Host "`nRunning: $Description" -ForegroundColor Yellow
    
    # Set environment variables for testing
    $env:TESTING = "true"
    $env:PYTHONPATH = "$PSScriptRoot\..;$env:PYTHONPATH"
    
    # Build pytest command
    $cmd = @("python", "-m", "pytest", $TestPath, "-v", "--tb=short", "--maxfail=5")
    
    if ($Verbose) {
        $cmd += "-s"
    }
    
    try {
        $result = & python -m pytest $TestPath -v --tb=short --maxfail=5
        $exitCode = $LASTEXITCODE
        
        if ($exitCode -eq 0) {
            Write-Host "SUCCESS: $Description completed successfully" -ForegroundColor Green
            return $true
        } else {
            Write-Host "ERROR: $Description failed with exit code $exitCode" -ForegroundColor Red
            return $false
        }
    } catch {
        Write-Host "ERROR: $Description failed with error: $_" -ForegroundColor Red
        return $false
    }
}

# Function to check Docker environment
function Test-DockerEnvironment {
    Write-Host "Checking Docker environment..." -ForegroundColor Yellow
    
    try {
        # Check if Docker is running
        $result = docker ps 2>&1
        if ($LASTEXITCODE -ne 0) {
            Write-Host "ERROR: Docker is not running or not accessible" -ForegroundColor Red
            return $false
        }
        
        # Check if our containers are running - look for LaborForge containers
        $result = docker ps --filter name=laborforge 2>&1
        if ($result -notmatch "laborforge") {
            Write-Host "ERROR: LaborForge containers not found. Make sure to run docker-compose up first." -ForegroundColor Red
            return $false
        }
        
        # Specifically check for the API container which we'll use for testing
        $result = docker ps --filter name=laborforge_api 2>&1
        if ($result -notmatch "laborforge_api") {
            Write-Host "ERROR: LaborForge API container not found. Make sure to run docker-compose up first." -ForegroundColor Red
            return $false
        }
        
        Write-Host "SUCCESS: Docker environment is ready" -ForegroundColor Green
        return $true
        
    } catch {
        Write-Host "ERROR: Error checking Docker environment: $_" -ForegroundColor Red
        return $false
    }
}

# Function to run Docker tests
function Run-DockerTests {
    Write-Host "Running tests in Docker container..." -ForegroundColor Yellow
    
    # Run tests in the laborforge_api container
    $cmd = "docker exec laborforge_api python -m pytest tests/ -v --tb=short --maxfail=5"
    
    try {
        Invoke-Expression $cmd
        $exitCode = $LASTEXITCODE
        
        if ($exitCode -eq 0) {
            Write-Host "SUCCESS: Docker tests completed successfully" -ForegroundColor Green
            return $true
        } else {
            Write-Host "ERROR: Docker tests failed with exit code $exitCode" -ForegroundColor Red
            return $false
        }
    } catch {
        Write-Host "ERROR: Docker tests failed with error: $_" -ForegroundColor Red
        return $false
    }
}

# Function to run specific test type
function Run-SpecificTestType {
    param(
        [string]$TestType,
        [bool]$Verbose = $false
    )
    
    $testMapping = @{
        'rbac' = @{
            'path' = 'tests\tenants\test_rbac_expanded.py'
            'description' = 'RBAC and Tenancy Expansion Tests'
        }
        'streaming' = @{
            'path' = 'tests\streaming\test_streaming_coverage.py'
            'description' = 'Streaming Coverage Enhancement Tests'
        }
        'tools' = @{
            'path' = 'tests\tools\test_tool_usage_e2e.py'
            'description' = 'Tool Usage E2E Tests'
        }
    }
    
    if ($testMapping.ContainsKey($TestType)) {
        $testInfo = $testMapping[$TestType]
        return Run-PytestTests -TestPath $testInfo.path -Description $testInfo.description -Verbose $Verbose
    } else {
        Write-Host "ERROR: Unknown test type: $TestType" -ForegroundColor Red
        Write-Host "Available types: $($testMapping.Keys -join ', ')" -ForegroundColor Yellow
        return $false
    }
}

# Main execution
if ($Docker) {
    if (-not (Test-DockerEnvironment)) {
        Write-Host "ERROR: Cannot proceed with Docker tests. Exiting." -ForegroundColor Red
        exit 1
    }
    $success = Run-DockerTests
    exit $(if ($success) { 0 } else { 1 })
}

# Run local tests
if ($TestType -eq "all") {
    Write-Host "Running all Phase 1 tests..." -ForegroundColor Yellow
    
    $testResults = @()
    
    # RBAC and Tenancy Tests
    $testResults += Run-PytestTests -TestPath "tests\tenants\test_rbac_expanded.py" -Description "RBAC and Tenancy Expansion Tests" -Verbose $Verbose
    
    # Streaming Coverage Tests  
    $testResults += Run-PytestTests -TestPath "tests\streaming\test_streaming_coverage.py" -Description "Streaming Coverage Enhancement Tests" -Verbose $Verbose
    
    # Tool Usage E2E Tests
    $testResults += Run-PytestTests -TestPath "tests\tools\test_tool_usage_e2e.py" -Description "Tool Usage E2E Tests" -Verbose $Verbose
    
    # Summary
    $passed = ($testResults | Where-Object { $_ -eq $true }).Count
    $total = $testResults.Count
    
    Write-Host "`nTest Summary:" -ForegroundColor Cyan
    Write-Host "Passed: $passed/$total" -ForegroundColor Green
    Write-Host "Failed: $($total - $passed)/$total" -ForegroundColor Red
    
    if ($passed -eq $total) {
        Write-Host "All Phase 1 tests passed!" -ForegroundColor Green
        exit 0
    } else {
        Write-Host "Some Phase 1 tests failed" -ForegroundColor Red
        exit 1
    }
} else {
    # Run specific test type
    $success = Run-SpecificTestType -TestType $TestType -Verbose $Verbose
    exit $(if ($success) { 0 } else { 1 })
} 