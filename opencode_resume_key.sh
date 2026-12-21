#!/bin/bash
DATEFMT=`date +"%Y%m%d_%H%M"`

chmod 0 /usr/local/bin/
brew update
brew upgrade opencode
chmod 755 /usr/local/bin/


ps -efww | grep headroom | awk '{ print $2};'  | xargs kill -15

/usr/local/bin/opencode --auto

