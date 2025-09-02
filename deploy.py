import modal
import os
import sys

def main():
    """Deploy the Campus Safety app to Modal"""
    print("Checking Modal installation...")
    
    try:
        # Check if modal volume exists
        print("Checking if campus-safety-volume exists...")
        try:
            modal.Volume.from_name("campus-safety-volume")
            print("Volume 'campus-safety-volume' already exists.")
        except Exception:
            print("Creating Modal volume 'campus-safety-volume'...")
            volume = modal.Volume.create("campus-safety-volume")
            print(f"Created volume with ID: {volume.id}")
    
        print("Deploying Campus Safety to Modal...")
        os.system(f"{sys.executable} modal_app.py")
        
        print("\nDeployment completed!")
        print("Your Campus Safety API should now be available at the URL provided above.")
        print("You can also view it in the Modal dashboard: https://modal.com/apps")
    
    except Exception as e:
        print(f"Error during deployment: {str(e)}")
        print("\nMake sure you're logged in to Modal. Run 'modal token new' if needed.")
        return 1
    
    return 0

if __name__ == "__main__":
    sys.exit(main())
