param(
    [Parameter(Mandatory = $true)]
    [ValidateSet("status", "mcp-down", "booking-api-down", "restore")]
    [string]$Action
)

$ErrorActionPreference = "Stop"

switch ($Action) {
    "status" {
        docker compose ps
    }
    "mcp-down" {
        Write-Host "Stopping MCP only. AI Agent requests should fail gracefully while MCP is unavailable."
        docker compose stop mcp-server
        Write-Host "Run your chat/API check now, then restore with: .\scripts\failure-injection.ps1 restore"
    }
    "booking-api-down" {
        Write-Host "Stopping Booking API only. MCP/Agent dependency calls should fail gracefully."
        docker compose stop booking-api
        Write-Host "Run your chat/API check now, then restore with: .\scripts\failure-injection.ps1 restore"
    }
    "restore" {
        Write-Host "Restoring application services. PostgreSQL volume is not removed or recreated."
        docker compose up -d postgres booking-api mcp-server ai-agent
        docker compose ps
    }
}
