#!/bin/bash
# DeltaKit V400 SSH-enable payload.
#
# FLSun's Speeder Pad ships a program, /sbin/cfgguard, that runs at every boot
# as root and, if a USB stick holds a file named update.bin, unpacks it and runs
# tmpdat/update.sh from it as root with no signature check. This is that
# update.sh. Packed into update.bin by build.sh.
#
# It exists so the owner of a Speeder Pad can get into it over SSH when they
# don't have the login, for example a used V400 whose previous owner changed the
# password. It turns SSH on and sets the DeltaKit default login (pi / deltakit
# and root / deltakit). CHANGE THE PASSWORD AFTER (passwd), especially before the
# printer is on a network you don't trust. It does nothing else.
LOG1=/home/pi/gcode_files/v400_update.log
LOG2=/home/pi/gcode_files/USB-Disk/v400_update.log

run() {
	echo "=== DeltaKit V400 ssh-enable $(date) ==="
	echo "root:deltakit" | chpasswd && echo "root password set to the DeltaKit default"
	echo "pi:deltakit"   | chpasswd && echo "pi password set to the DeltaKit default"
	sed -i "s/^#*PermitRootLogin.*/PermitRootLogin yes/" /etc/ssh/sshd_config
	sed -i "s/^#*PasswordAuthentication.*/PasswordAuthentication yes/" /etc/ssh/sshd_config
	systemctl enable ssh 2> /dev/null
	service ssh restart 2> /dev/null || systemctl restart ssh 2> /dev/null
	echo "sshd enabled and restarted"
	echo "DONE. Log in with: ssh pi@<printer-ip>  (password: deltakit), then change it with: passwd"
}

# Log where Mainsail/Fluidd can download it (gcode_files) and onto the stick too.
run > "$LOG1" 2>&1
cp -f "$LOG1" "$LOG2" 2> /dev/null || true
