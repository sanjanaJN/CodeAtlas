import subprocess

def create_order(order):
    return bill(order)

def bill(order):
    return subprocess.run(["java", "Billing", str(order)])
